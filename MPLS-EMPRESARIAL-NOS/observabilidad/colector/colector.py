#!/usr/bin/env python3
"""Colector de solo lectura para la variante RouterOS de la L3VPN.

Cada 15 s pregunta, sin cambiar configuración:

- ``/salud`` desde ``pc-a`` y desde ``pc-b``, por la red del cliente
- la ruta que PE1 tiene instalada hacia la loopback de PE2
- la sesión BFD de P1 hacia P2
- los contadores de bytes de los cinco enlaces del núcleo, un extremo cada uno
- vecindades OSPF, sesiones LDP, la sesión VPNv4 y el eBGP de acceso

La fuente es la API REST de RouterOS 7.24.5 en la red de gestión.
El JSON se normaliza al mismo formato interno que consumen los
tableros. No se copian métricas del laboratorio FRR. RouterOS no
publica el tiempo en estado de LDP: el tablero lo deja en «Sin dato».
Los bytes salen de una sola veth por enlace del núcleo, sin sumar el
extremo contrario.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor

SOCK = os.environ.get("DOCKER_SOCK", "/var/run/docker.sock")
PREFIJO = os.environ.get("PREFIJO_CONTENEDOR", "clab-mpls-nos")
INTERVALO = 15
FRESCURA_FALLOS = 2
PUERTO = 9105
OBJETIVO = "10.255.255.3/32"
# Valores publicados por Containerlab para mikrotik_chr. Se sustituyen
# con ROS_USUARIO y ROS_CLAVE si el laboratorio usa otras credenciales.
ROS_USUARIO = os.environ.get("ROS_USUARIO", "admin")
ROS_CLAVE = os.environ.get("ROS_CLAVE", "admin")
MGMT = {
    "pe1": "172.20.22.11",
    "p": "172.20.22.12",
    "pe2": "172.20.22.13",
    "p2": "172.20.22.14",
}

# RouterOS suma el costo 1 de la loopback. Principal: 10+10+10+1.
# Respaldo directo: 60+10+1. El respaldo lejano sale por el mismo
# ether3 con métrica 101 y no debe etiquetarse como principal.
CAMINO_PRINCIPAL = ("10.0.12.1", "ether3", 31, "P1")
CAMINO_RESPALDO = ("10.0.14.1", "ether4", 71, "P2")
BFD_P1_P2 = ("10.0.24.1", "ether4")

NOMBRE_NODO = {"pe1": "PE1", "pe2": "PE2", "p": "P1", "p2": "P2"}
NOMBRE_ROUTER = {
    "10.255.255.1": "PE1",
    "10.255.255.2": "P1",
    "10.255.255.3": "PE2",
    "10.255.255.4": "P2",
}
EBGPS = (
    ("pe1", "CUST", "192.168.1.1", "CE1 · sucursal A", "CUST · empresa A"),
    ("pe1", "CUST_B", "192.168.11.1", "CE · sucursal B", "CUST_B · empresa B"),
    ("pe2", "CUST", "192.168.2.1", "CE2 · centro A", "CUST · empresa A"),
    ("pe2", "CUST_B", "192.168.12.1", "CE · centro B", "CUST_B · empresa B"),
)
# Un extremo por enlace. etherN de RouterOS es eth(N-1) en el contenedor:
# ether1 es la gestión. No se suma el contador del otro extremo.
MEDICION = (
    ("pe1", "eth2", "PE1 — P1", "PE1", "ether3"),
    ("p", "eth3", "P1 — P2", "P1", "ether4"),
    ("p2", "eth2", "P2 — PE2", "P2", "ether3"),
    ("pe1", "eth3", "PE1 — P2", "PE1", "ether4"),
    ("p", "eth2", "P1 — PE2", "P1", "ether3"),
)

# Inventario sacado de mpls-empresa.clab.yml y de configs/*/frr.conf.
# OSPF y LDP se observan en los dos extremos: una adyacencia son dos filas.
# (nodo, router-id del vecino, interfaz local)
OSPF_ESPERADO = (
    ("pe1", "10.255.255.2", "ether3"),
    ("pe1", "10.255.255.4", "ether4"),
    ("pe2", "10.255.255.2", "ether2"),
    ("pe2", "10.255.255.4", "ether4"),
    ("p", "10.255.255.1", "ether2"),
    ("p", "10.255.255.3", "ether3"),
    ("p", "10.255.255.4", "ether4"),
    ("p2", "10.255.255.2", "ether2"),
    ("p2", "10.255.255.3", "ether3"),
    ("p2", "10.255.255.1", "ether4"),
)
# LDP no trae interfaz. Es la sesión entre router-id, no el estado del cable.
LDP_ESPERADO = (
    ("pe1", "10.255.255.2"),
    ("pe1", "10.255.255.4"),
    ("pe2", "10.255.255.2"),
    ("pe2", "10.255.255.4"),
    ("p", "10.255.255.1"),
    ("p", "10.255.255.3"),
    ("p", "10.255.255.4"),
    ("p2", "10.255.255.1"),
    ("p2", "10.255.255.2"),
    ("p2", "10.255.255.3"),
)
# BFD solo en el camino principal, en los dos extremos. (nodo, peer, interfaz, enlace)
BFD_ESPERADO = (
    ("pe1", "10.0.12.1", "ether3", "PE1 — P1"),
    ("p", "10.0.12.0", "ether2", "PE1 — P1"),
    ("p", "10.0.24.1", "ether4", "P1 — P2"),
    ("p2", "10.0.24.0", "ether2", "P1 — P2"),
    ("p2", "10.0.43.1", "ether3", "P2 — PE2"),
    ("pe2", "10.0.43.0", "ether4", "P2 — PE2"),
)
# Extremos OSPF de cada enlace del núcleo: (router, vecino, interfaz) en los dos lados.
ENLACES_NUCLEO = (
    ("PE1 — P1", "principal", "si", (("PE1", "P1", "ether3"), ("P1", "PE1", "ether2"))),
    ("P1 — P2", "principal", "no", (("P1", "P2", "ether4"), ("P2", "P1", "ether2"))),
    ("P2 — PE2", "principal", "no", (("P2", "PE2", "ether3"), ("PE2", "P2", "ether4"))),
    ("PE1 — P2", "respaldo", "si", (("PE1", "P2", "ether4"), ("P2", "PE1", "ether4"))),
    ("P1 — PE2", "alternativo", "no", (("P1", "PE2", "ether3"), ("PE2", "P1", "ether2"))),
)
VPN_ESPERADO = ("pe1", "10.255.255.3", "PE1 — PE2")
PREFIJO_VRF = "10.20.20.0/24"
INTERVALO_RECURSOS = 45
FRESCURA_RECURSOS = 120

SONDA = """
import importlib.util
import os
import time
os.environ["TIMEOUT"] = "2"
spec = importlib.util.spec_from_file_location("cliente", "/opt/pedidos/cliente.py")
cliente = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cliente)
inicio = time.perf_counter()
try:
    codigo = cliente.llamar("/salud")
except Exception as exc:
    print("sin respuesta: %s" % exc)
    codigo = 0
print("__ms__%d" % int(round((time.perf_counter() - inicio) * 1000)))
print("__codigo__%s" % codigo)
"""

CANDADO = threading.Lock()
RECURSOS_CANDADO = threading.Lock()
TEXTO = {"cuerpo": ""}
LISTO = {"ok": False}
RECURSOS = {"cuando": None, "vm_cpu": None, "vm_mem": None, "vm_total": None, "contenedores": []}
_VM_PREV = {"total": None, "idle": None}


class ErrorDocker(RuntimeError):
    """El motor de Docker no pudo ejecutar el comando de solo lectura."""


class Recuerdo:
    """Conserva la última lectura buena y la olvida tras dos fallos."""

    def __init__(self) -> None:
        self.valor = None
        self.fallos = 0

    def actualizar(self, ok: bool, nuevo):
        if ok:
            self.fallos = 0
            self.valor = nuevo
            return nuevo
        self.fallos += 1
        if self.fallos >= FRESCURA_FALLOS:
            self.valor = None
        return self.valor


MEMORIA = {
    "sonda-a": Recuerdo(),
    "sonda-b": Recuerdo(),
    "camino": Recuerdo(),
    "bfd": Recuerdo(),
    "contadores": Recuerdo(),
    "pe1": Recuerdo(),
    "pe2": Recuerdo(),
    "p": Recuerdo(),
    "p2": Recuerdo(),
}


def contenedor(nodo: str) -> str:
    return f"{PREFIJO}-{nodo}"


def _conectar() -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(8)
    sock.connect(SOCK)
    return sock


def _desempaquetar(cabecera: str, resto: bytes) -> bytes:
    if "transfer-encoding: chunked" not in cabecera.lower():
        return resto
    salida = bytearray()
    indice = 0
    while indice < len(resto):
        fin = resto.find(b"\r\n", indice)
        if fin < 0:
            break
        tamano = int(resto[indice:fin].split(b";", 1)[0] or b"0", 16)
        if tamano == 0:
            break
        inicio = fin + 2
        salida += resto[inicio : inicio + tamano]
        indice = inicio + tamano + 2
    return bytes(salida)


def _peticion(metodo: str, ruta: str, cuerpo: dict | None) -> tuple[int, bytes]:
    datos = b"" if cuerpo is None else json.dumps(cuerpo).encode()
    mensaje = (
        f"{metodo} {ruta} HTTP/1.1\r\n"
        "Host: docker\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(datos)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode() + datos
    sock = _conectar()
    try:
        sock.sendall(mensaje)
        crudo = bytearray()
        while True:
            trozo = sock.recv(65536)
            if not trozo:
                break
            crudo += trozo
    finally:
        sock.close()
    cabecera, _, resto = bytes(crudo).partition(b"\r\n\r\n")
    texto = cabecera.decode("latin1", "replace")
    estado = int(texto.split("\r\n", 1)[0].split()[1])
    return estado, _desempaquetar(texto, resto)


def _leer_tramas(sock: socket.socket, inicial: bytes) -> str:
    buf = bytearray(inicial)
    salida = bytearray()
    error = bytearray()

    def recibir() -> bool:
        try:
            trozo = sock.recv(65536)
        except socket.timeout:
            return False
        if not trozo:
            return False
        buf.extend(trozo)
        return True

    if not buf and not recibir():
        return ""
    en_tramas = len(buf) >= 8 and buf[0] in (0, 1, 2) and buf[1:4] == b"\x00\x00\x00"
    if not en_tramas:
        while recibir():
            pass
        return buf.decode("utf-8", "replace")
    while True:
        while len(buf) < 8:
            if not recibir():
                return salida.decode("utf-8", "replace")
        tamano = int.from_bytes(buf[4:8], "big")
        tipo = buf[0]
        del buf[:8]
        while len(buf) < tamano:
            if not recibir():
                return salida.decode("utf-8", "replace")
        payload = bytes(buf[:tamano])
        del buf[:tamano]
        if tipo == 2:
            error += payload
        else:
            salida += payload
    return salida.decode("utf-8", "replace")


def ejecutar(nodo: str, cmd: list[str], timeout: float = 8) -> str:
    """Ejecuta un comando en el contenedor y devuelve su salida estándar."""
    estado, cuerpo = _peticion(
        "POST",
        f"/containers/{contenedor(nodo)}/exec",
        {"AttachStdout": True, "AttachStderr": True, "Tty": False, "Cmd": cmd},
    )
    if estado >= 300:
        raise ErrorDocker(cuerpo[:240].decode("utf-8", "replace"))
    ident = json.loads(cuerpo)["Id"]
    sock = _conectar()
    sock.settimeout(timeout)
    datos = json.dumps({"Detach": False, "Tty": False}).encode()
    mensaje = (
        f"POST /exec/{ident}/start HTTP/1.1\r\n"
        "Host: docker\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(datos)}\r\n"
        "Connection: Upgrade\r\n"
        "Upgrade: tcp\r\n\r\n"
    ).encode() + datos
    try:
        sock.sendall(mensaje)
        crudo = bytearray()
        while b"\r\n\r\n" not in crudo:
            trozo = sock.recv(65536)
            if not trozo:
                break
            crudo += trozo
        cabecera, _, resto = bytes(crudo).partition(b"\r\n\r\n")
        texto = cabecera.decode("latin1", "replace")
        codigo = int(texto.split("\r\n", 1)[0].split()[1])
        if codigo >= 300:
            raise ErrorDocker(resto[:240].decode("utf-8", "replace"))
        return _leer_tramas(sock, resto)
    finally:
        sock.close()


def secciones(texto: str) -> dict[str, str]:
    actual = None
    buf: list[str] = []
    salida: dict[str, str] = {}
    for linea in texto.splitlines():
        if linea.startswith("---") and linea.endswith("---") and len(linea) > 6:
            if actual is not None:
                salida[actual] = "\n".join(buf)
            actual = linea.strip("-")
            buf = []
        elif actual is not None:
            buf.append(linea)
    if actual is not None:
        salida[actual] = "\n".join(buf)
    return salida


def extraer_json(texto: str):
    inicio = next((i for i, ch in enumerate(texto) if ch in "{["), None)
    if inicio is None:
        raise ValueError(texto.strip()[:180] or "sin json")
    return json.JSONDecoder().raw_decode(texto[inicio:])[0]


def vtysh(marca: str, consulta: str) -> str:
    return f"echo '---{marca}---'\nvtysh -c {shlex.quote(consulta)}\n"


def guion_router(nodo: str) -> str:
    partes = [
        vtysh("OSPF", "show ip ospf neighbor json"),
        vtysh("LDP", "show mpls ldp neighbor json"),
        vtysh("BFD", "show bfd peers json"),
    ]
    if nodo == "pe1":
        partes.insert(0, vtysh("RUTA", f"show ip route {OBJETIVO} json"))
        partes.append(vtysh("VPN", "show bgp ipv4 vpn summary json"))
        partes.append(vtysh("RUTA_CUST", f"show ip route vrf CUST {PREFIJO_VRF} json"))
        partes.append(vtysh("RUTA_CUSTB", f"show ip route vrf CUST_B {PREFIJO_VRF} json"))
    if nodo in ("pe1", "pe2"):
        partes.append(vtysh("CUST", "show bgp vrf CUST summary json"))
        partes.append(vtysh("CUSTB", "show bgp vrf CUST_B summary json"))
    return "".join(partes)


def guion_contadores(ifaces: list[str]) -> str:
    lineas = []
    for iface in ifaces:
        marca = iface.upper()
        lineas.append(f"echo '---{marca}RX---'")
        lineas.append(f"cat /sys/class/net/{iface}/statistics/rx_bytes || echo ERR")
        lineas.append(f"echo '---{marca}TX---'")
        lineas.append(f"cat /sys/class/net/{iface}/statistics/tx_bytes || echo ERR")
    return "\n".join(lineas) + "\n"


def interpretar_sonda(texto: str, empresa: str) -> dict:
    """Traduce la salida de cliente.py a un estado del tablero.

    1 disponible, 0 sin respuesta, 2 empresa incorrecta. La latencia solo
    existe cuando hubo una respuesta HTTP.
    """
    codigo_http = None
    cuerpo = None
    milis = None
    for linea in texto.splitlines():
        limpia = linea.strip()
        if limpia.startswith("__ms__"):
            milis = int(limpia[6:])
            continue
        if limpia.startswith("__codigo__"):
            continue
        if limpia.startswith("sin respuesta"):
            return {"estado": 0, "latencia": None}
        if codigo_http is None and limpia.isdigit():
            codigo_http = int(limpia)
            continue
        if cuerpo is None and limpia.startswith("{"):
            cuerpo = limpia
    if codigo_http != 200 or not cuerpo:
        return {"estado": 0, "latencia": None}
    try:
        doc = json.loads(cuerpo)
    except json.JSONDecodeError:
        return {"estado": 0, "latencia": None}
    latencia = None if milis is None else milis / 1000
    if doc.get("empresa") == empresa:
        return {"estado": 1, "latencia": latencia}
    if "empresa" in doc:
        return {"estado": 2, "latencia": latencia}
    return {"estado": 0, "latencia": None}


def clasificar_ruta(doc) -> dict:
    """Clasifica la ruta instalada hacia la loopback de PE2.

    1 principal, 2 respaldo, 3 otro camino, 0 sin ruta.
    """
    entradas = doc.get(OBJETIVO) if isinstance(doc, dict) else None
    if isinstance(entradas, dict):
        entradas = [entradas]
    if not entradas:
        return {"clase": 0, "salto": "—", "interfaz": "—", "extremo": "ninguno", "metrica": None}
    elegida = next((item for item in entradas if item.get("selected")), entradas[0])
    saltos = elegida.get("nexthops") or []
    salto = next((item for item in saltos if item.get("fib") or item.get("active")), None)
    if salto is None and saltos:
        salto = saltos[0]
    if not salto:
        return {"clase": 0, "salto": "—", "interfaz": "—", "extremo": "ninguno", "metrica": None}
    ip = salto.get("ip") or "—"
    iface = salto.get("interfaceName") or salto.get("interface") or "—"
    try:
        metrica = int(elegida.get("metric"))
    except (TypeError, ValueError):
        metrica = None
    clase = 3
    extremo = "otro"
    if (ip, iface, metrica, "P1") == CAMINO_PRINCIPAL:
        clase, extremo = 1, "P1"
    elif (ip, iface, metrica, "P2") == CAMINO_RESPALDO:
        clase, extremo = 2, "P2"
    return {"clase": clase, "salto": ip, "interfaz": iface, "extremo": extremo, "metrica": metrica}


def clasificar_bfd(doc) -> dict:
    pares = doc if isinstance(doc, list) else []
    if isinstance(doc, dict):
        pares = doc.get("peers") or doc.get("bfdPeers") or []
    for par in pares:
        ip = par.get("peer") or ""
        iface = par.get("interface") or ""
        if (ip, iface) == BFD_P1_P2:
            estado = 1 if str(par.get("status", "")).lower() == "up" else 0
            return {"estado": estado}
    return {"estado": 0}


def segundos_texto(texto) -> int | None:
    """Interpreta los temporizadores que FRR escribe como texto.

    Acepta ``10h56m04s`` y ``10:55:54``. El último campo con tres partes es
    horas:minutos:segundos, también cuando las horas pasan de 23.
    """
    if texto is None:
        return None
    bruto = str(texto).strip()
    if not bruto:
        return None
    if "h" in bruto or "m" in bruto:
        total = 0
        numero = ""
        factores = {"h": 3600, "m": 60, "s": 1}
        for caracter in bruto:
            if caracter.isdigit():
                numero += caracter
                continue
            if caracter in factores and numero:
                total += int(numero) * factores[caracter]
                numero = ""
        return total or None
    partes = bruto.split(":")
    if len(partes) == 3 and all(parte.isdigit() for parte in partes):
        horas, minutos, segundos = (int(parte) for parte in partes)
        return horas * 3600 + minutos * 60 + segundos
    if len(partes) == 2 and all(parte.isdigit() for parte in partes):
        minutos, segundos = (int(parte) for parte in partes)
        return minutos * 60 + segundos
    return None


def segundos_ms(valor) -> int | None:
    try:
        return int(int(valor) / 1000)
    except (TypeError, ValueError):
        return None


class Reloj:
    """Recuerda desde cuándo este proceso ve el valor actual de una clave.

    Un reinicio olvida el tramo anterior. La cifra es un límite inferior.
    """

    def __init__(self) -> None:
        self.visto: dict[tuple, tuple] = {}

    def desde(self, clave: tuple, valor, ahora: float) -> int:
        previo = self.visto.get(clave)
        if previo is None or previo[0] != valor:
            self.visto[clave] = (valor, ahora)
        return int(self.visto[clave][1])


RELOJ = Reloj()


def _fila(
    protocolo: str,
    router: str,
    vecino: str,
    interfaz: str,
    vrf: str,
    estado: str,
    valor: int,
    segundos,
    inventario: str,
    as_remoto: str = "—",
    prefijos=None,
) -> dict:
    return {
        "protocolo": protocolo,
        "router": router,
        "vecino": vecino,
        "interfaz": interfaz,
        "vrf": vrf,
        "estado": estado,
        "valor": valor,
        "segundos": segundos,
        "inventario": inventario,
        "as_remoto": as_remoto,
        "prefijos": prefijos,
        "atencion": "no" if valor == 1 else "si",
        "clave": "|".join((protocolo, router, vecino, interfaz, vrf)),
    }


def filas_ospf(nodo: str, doc) -> list[dict]:
    router = NOMBRE_NODO[nodo]
    esperados = [item for item in OSPF_ESPERADO if item[0] == nodo]
    if not isinstance(doc, dict):
        return [
            _fila("OSPF", router, nombre_router(rid), iface, "núcleo", "sin datos", 3, None, "si")
            for _, rid, iface in esperados
        ]
    vistos = {}
    for ident, sesiones in (doc.get("neighbors") or {}).items():
        for sesion in sesiones or []:
            iface = str(sesion.get("ifaceName") or "").split(":", 1)[0] or "—"
            convergido = sesion.get("converged") or ""
            estado = "Full" if convergido == "Full" or str(sesion.get("state", "")).startswith("Full") else (
                str(sesion.get("state") or "desconocido")
            )
            vistos[(str(ident), iface)] = {
                "estado": estado,
                "segundos": segundos_ms(sesion.get("upTimeInMsec")),
                "full": estado == "Full",
            }
    filas = []
    claves = set()
    for _, rid, iface in esperados:
        claves.add((str(rid), iface))
        visto = vistos.get((str(rid), iface))
        if visto is None:
            filas.append(_fila("OSPF", router, nombre_router(rid), iface, "núcleo", "ausente", 2, None, "si"))
            continue
        filas.append(
            _fila(
                "OSPF",
                router,
                nombre_router(rid),
                iface,
                "núcleo",
                visto["estado"],
                1 if visto["full"] else 0,
                visto["segundos"],
                "si",
            )
        )
    for (rid, iface), visto in vistos.items():
        if (rid, iface) in claves:
            continue
        filas.append(
            _fila(
                "OSPF",
                router,
                nombre_router(rid),
                iface,
                "núcleo",
                visto["estado"],
                1 if visto["full"] else 0,
                visto["segundos"],
                "no",
            )
        )
    return filas


def filas_ldp(nodo: str, doc) -> list[dict]:
    router = NOMBRE_NODO[nodo]
    esperados = [item for item in LDP_ESPERADO if item[0] == nodo]
    if not isinstance(doc, dict):
        return [
            _fila("LDP", router, nombre_router(rid), "—", "núcleo", "sin datos", 3, None, "si")
            for _, rid in esperados
        ]
    vecinos = doc.get("neighbors")
    if isinstance(vecinos, dict):
        vecinos = list(vecinos.values())
    vistos = {}
    for sesion in vecinos or []:
        if not isinstance(sesion, dict):
            continue
        ident = str(sesion.get("neighborId") or sesion.get("neighbor") or "")
        estado = str(sesion.get("state") or "desconocido")
        vistos[ident] = {"estado": estado, "segundos": segundos_texto(sesion.get("upTime"))}
    filas = []
    for _, rid in esperados:
        visto = vistos.get(str(rid))
        if visto is None:
            filas.append(_fila("LDP", router, nombre_router(rid), "—", "núcleo", "ausente", 2, None, "si"))
            continue
        operativo = visto["estado"] == "OPERATIONAL"
        filas.append(
            _fila(
                "LDP",
                router,
                nombre_router(rid),
                "—",
                "núcleo",
                visto["estado"],
                1 if operativo else 0,
                visto["segundos"],
                "si",
            )
        )
    return filas


def filas_bfd(nodo: str, doc) -> list[dict]:
    router = NOMBRE_NODO[nodo]
    esperados = [item for item in BFD_ESPERADO if item[0] == nodo]
    pares = doc if isinstance(doc, list) else None
    if isinstance(doc, dict):
        pares = doc.get("peers") or doc.get("bfdPeers")
    if not isinstance(pares, list):
        return [
            _fila("BFD", router, enlace, iface, "núcleo", "sin datos", 3, None, "si")
            for _, peer, iface, enlace in esperados
        ]
    vistos = {}
    for par in pares:
        if not isinstance(par, dict):
            continue
        ip = str(par.get("peer") or "")
        iface = str(par.get("interface") or "")
        arriba = str(par.get("status", "")).lower() == "up"
        try:
            segundos = int(par.get("uptime"))
        except (TypeError, ValueError):
            segundos = None
        vistos[(ip, iface)] = {"arriba": arriba, "estado": str(par.get("status") or "desconocido"), "segundos": segundos}
    filas = []
    for _, peer, iface, enlace in esperados:
        visto = vistos.get((peer, iface))
        nombre = f"{enlace}"
        if visto is None:
            filas.append(_fila("BFD", router, nombre, iface, "núcleo", "ausente", 2, None, "si"))
            continue
        filas.append(
            _fila(
                "BFD",
                router,
                nombre,
                iface,
                "núcleo",
                "up" if visto["arriba"] else visto["estado"],
                1 if visto["arriba"] else 0,
                visto["segundos"] if visto["arriba"] else visto["segundos"],
                "si",
            )
        )
    return filas


def _peer_bgp(doc, ip: str):
    if not isinstance(doc, dict):
        return None
    return pares_bgp(doc).get(ip)


def filas_vpn(nodo: str, doc) -> list[dict]:
    if nodo != "pe1":
        return []
    _, ip, nombre = VPN_ESPERADO
    if not isinstance(doc, dict):
        return [_fila("VPNv4", "PE1", nombre, "—", "vpn", "sin datos", 3, None, "si", "65000")]
    peer = _peer_bgp(doc, ip)
    if not isinstance(peer, dict):
        return [_fila("VPNv4", "PE1", nombre, "—", "vpn", "ausente", 2, None, "si", "65000")]
    estado = texto_bgp(peer)
    prefijos = peer.get("pfxRcd")
    try:
        prefijos = int(prefijos)
    except (TypeError, ValueError):
        prefijos = None
    return [
        _fila(
            "VPNv4",
            "PE1",
            nombre,
            "—",
            "vpn",
            estado,
            1 if estado == "Established" else 0,
            segundos_ms(peer.get("peerUptimeMsec")),
            "si",
            str(peer.get("remoteAs") or "65000"),
            prefijos,
        )
    ]


def filas_ebgp(nodo: str, leido: dict | None) -> list[dict]:
    router = NOMBRE_NODO[nodo]
    filas = []
    marcas = {"CUST": "CUST", "CUST_B": "CUSTB"}
    for origen, vrf, ip, vecino, vrf_texto in EBGPS:
        if origen != nodo:
            continue
        doc = None if not leido else leido.get(marcas[vrf])
        as_configurado = {
            "192.168.1.1": "65101",
            "192.168.11.1": "65201",
            "192.168.2.1": "65102",
            "192.168.12.1": "65202",
        }[ip]
        if not isinstance(doc, dict):
            filas.append(_fila("eBGP", router, vecino, "—", vrf_texto, "sin datos", 3, None, "si", as_configurado))
            continue
        peer = _peer_bgp(doc, ip)
        if not isinstance(peer, dict):
            filas.append(_fila("eBGP", router, vecino, "—", vrf_texto, "ausente", 2, None, "si", as_configurado))
            continue
        estado = texto_bgp(peer)
        try:
            prefijos = int(peer.get("pfxRcd"))
        except (TypeError, ValueError):
            prefijos = None
        filas.append(
            _fila(
                "eBGP",
                router,
                vecino,
                "—",
                vrf_texto,
                estado,
                1 if estado == "Established" else 0,
                segundos_ms(peer.get("peerUptimeMsec")),
                "si",
                str(peer.get("remoteAs") or as_configurado),
                prefijos,
            )
        )
    return filas


def sesiones_de(nodo: str, leido: dict | None) -> list[dict]:
    return (
        filas_ospf(nodo, None if not leido else leido.get("OSPF"))
        + filas_ldp(nodo, None if not leido else leido.get("LDP"))
        + filas_bfd(nodo, None if not leido else leido.get("BFD"))
        + filas_vpn(nodo, None if not leido else leido.get("VPN"))
        + filas_ebgp(nodo, leido)
    )


def interpretar_ruta_vrf(doc, vrf: str) -> dict:
    """Siguiente salto y etiquetas de 10.20.20.0/24 tal como las entrega FRR.

    La etiqueta de transporte es la primera del salto que está en la FIB
    cuando hay dos. La etiqueta VPN es la última. No hay valores fijos.
    """
    vacio = {
        "vrf": vrf,
        "estado": "sin datos",
        "valor": 3,
        "siguiente_salto": "—",
        "interfaz": "—",
        "etiqueta_transporte": "—",
        "etiqueta_vpn": "—",
        "salto_bgp": "—",
        "segundos": None,
    }
    if not isinstance(doc, dict):
        return vacio
    entradas = doc.get(PREFIJO_VRF)
    if isinstance(entradas, dict):
        entradas = [entradas]
    if not entradas:
        vacio.update(estado="ausente", valor=2)
        return vacio
    elegida = next((item for item in entradas if item.get("selected")), entradas[0])
    saltos = elegida.get("nexthops") or []
    fib = next((item for item in saltos if item.get("fib")), None)
    if fib is None:
        fib = next((item for item in saltos if item.get("active") and item.get("interfaceName")), None)
    recursivo = next((item for item in saltos if item.get("recursive")), None)
    etiquetas = []
    if fib:
        etiquetas = [str(item) for item in (fib.get("labels") or [])]
    transporte = etiquetas[0] if len(etiquetas) >= 2 else "—"
    vpn = etiquetas[-1] if etiquetas else "—"
    if recursivo and not etiquetas:
        vpn_rec = [str(item) for item in (recursivo.get("labels") or [])]
        vpn = vpn_rec[-1] if vpn_rec else "—"
    return {
        "vrf": vrf,
        "estado": "instalada",
        "valor": 1,
        "siguiente_salto": (fib or {}).get("ip") or "—",
        "interfaz": (fib or {}).get("interfaceName") or (fib or {}).get("interface") or "—",
        "etiqueta_transporte": transporte,
        "etiqueta_vpn": vpn,
        "salto_bgp": (recursivo or {}).get("ip") or "—",
        "segundos": segundos_texto(elegida.get("uptime")),
    }


def origen_del_enlace(camino: dict | None, nombre: str) -> str:
    """instalado: el salto de PE1 sale por ese enlace. inferido: el resto del
    recorrido se deduce de ese salto y de la topología. no: no está en el camino.
    """
    if not camino:
        return "no"
    clase = camino.get("clase")
    if clase == 1:
        if nombre == "PE1 — P1":
            return "instalado"
        if nombre in {"P1 — P2", "P2 — PE2"}:
            return "inferido"
    elif clase == 2:
        if nombre == "PE1 — P2":
            return "instalado"
        if nombre == "P2 — PE2":
            return "inferido"
    elif clase == 3 and camino.get("metrica") == 101 and camino.get("interfaz") == "ether3":
        if nombre == "PE1 — P1":
            return "instalado"
        if nombre == "P1 — PE2":
            return "inferido"
    elif clase == 3 and camino.get("interfaz") == "ether3" and nombre == "PE1 — P1":
        return "instalado"
    elif clase == 3 and camino.get("interfaz") == "ether4" and nombre == "PE1 — P2":
        return "instalado"
    return "no"


def enlaces_del_camino(camino: dict | None) -> set[str]:
    """Enlaces del núcleo que explica la ruta instalada en PE1."""
    return {nombre for nombre, *_resto in ENLACES_NUCLEO if origen_del_enlace(camino, nombre) != "no"}


def papel_enlace(camino: dict | None, nombre: str) -> int:
    """Color del trazo. 0 sin datos, 1 sin ruta, 2 fuera, 3 principal,
    4 respaldo, 5 otro, 6 principal inferido, 7 respaldo inferido, 8 otro inferido.
    """
    if not isinstance(camino, dict):
        return 0
    if camino.get("clase") == 0:
        return 1
    origen = origen_del_enlace(camino, nombre)
    if origen == "no":
        return 2
    inferido = origen == "inferido"
    clase = camino.get("clase")
    if clase == 1:
        return 6 if inferido else 3
    if clase == 2:
        return 7 if inferido else 4
    if clase == 3:
        return 8 if inferido else 5
    return 0


def vista_enlace(estado: int, origen: str) -> int:
    """0 sin datos, 1 caído, 2 disponible y fuera del camino, 3 en camino por el salto, 4 inferido."""
    if estado == 3:
        return 0
    if estado == 0:
        return 1
    if origen == "instalado":
        return 3
    if origen == "inferido":
        return 4
    return 2


def estado_enlace(filas: list[dict], extremos: tuple) -> int:
    """1 si los dos extremos OSPF están en Full, 0 si alguno no, 3 si falta la consulta."""

    def valor(router: str, vecino: str, iface: str):
        for fila in filas:
            if (
                fila["protocolo"] == "OSPF"
                and fila["inventario"] == "si"
                and fila["router"] == router
                and fila["vecino"] == vecino
                and fila["interfaz"] == iface
            ):
                return fila["valor"]
        return 3

    lados = [valor(*extremo) for extremo in extremos]
    if any(lado == 3 for lado in lados):
        return 3
    if all(lado == 1 for lado in lados):
        return 1
    return 0


def nombre_router(identificador: str) -> str:
    return NOMBRE_ROUTER.get(identificador, identificador)


def texto_bgp(peer: dict) -> str:
    estado = str(peer.get("state", "") or "")
    if estado.isdigit():
        return "no establecida"
    return estado or "desconocido"


def pares_bgp(doc) -> dict:
    if not isinstance(doc, dict):
        return {}
    if isinstance(doc.get("peers"), dict):
        return doc["peers"]
    uni = doc.get("ipv4Unicast") or {}
    pares = uni.get("peers") if isinstance(uni, dict) else None
    return pares if isinstance(pares, dict) else {}


def vecinos_ospf(doc) -> list[dict]:
    vecinos = doc.get("neighbors") if isinstance(doc, dict) else None
    if not isinstance(vecinos, dict):
        return []
    filas = []
    for ident, sesiones in vecinos.items():
        for sesion in sesiones or []:
            iface = str(sesion.get("ifaceName") or "")
            interfaz = iface.split(":", 1)[0] or "—"
            convergido = sesion.get("converged") or ""
            estado = "Full" if convergido == "Full" or str(sesion.get("state", "")).startswith("Full") else (
                sesion.get("state") or "desconocido"
            )
            filas.append(
                {
                    "vecino": nombre_router(ident),
                    "interfaz": interfaz,
                    "estado": str(estado),
                }
            )
    return filas or [{"vecino": "ninguno", "interfaz": "—", "estado": "sin vecinos"}]


def sesiones_ldp(doc) -> list[dict]:
    vecinos = doc.get("neighbors") if isinstance(doc, dict) else None
    if isinstance(vecinos, dict):
        vecinos = list(vecinos.values())
    if not isinstance(vecinos, list):
        return [{"vecino": "ninguno", "estado": "sin sesiones"}]
    filas = []
    for sesion in vecinos:
        if not isinstance(sesion, dict):
            continue
        ident = str(sesion.get("neighborId") or sesion.get("neighbor") or "")
        filas.append({"vecino": nombre_router(ident), "estado": str(sesion.get("state") or "desconocido")})
    return filas or [{"vecino": "ninguno", "estado": "sin sesiones"}]


def leer_marcado(nodo: str, guion: str) -> dict[str, object]:
    texto = ejecutar(nodo, ["sh", "-c", guion])
    partes = secciones(texto)
    leido: dict[str, object] = {}
    for marca, contenido in partes.items():
        try:
            leido[marca] = extraer_json(contenido) if marca not in {
                "ETH2RX",
                "ETH2TX",
                "ETH3RX",
                "ETH3TX",
            } else int(contenido.strip())
        except (ValueError, json.JSONDecodeError):
            leido[marca] = None
    return leido


def leer_sonda(nodo: str, empresa: str) -> dict:
    texto = ejecutar(nodo, ["python3", "-c", SONDA], timeout=8)
    resultado = interpretar_sonda(texto, empresa)
    resultado["cuando"] = time.time()
    return resultado


def segundos_ros(texto) -> int | None:
    """Lee un temporizador de RouterOS, como ``1m20s340ms`` o ``9s``."""
    if texto is None:
        return None
    piezas = re.findall(r"(\d+)(ms|h|m|s)", str(texto))
    if not piezas:
        return None
    factores = {"h": 3600, "m": 60, "s": 1}
    total = 0
    for cantidad, unidad in piezas:
        if unidad == "ms":
            continue
        total += int(cantidad) * factores[unidad]
    return total


def ros_get(nodo: str, ruta: str):
    direccion = MGMT[nodo]
    solicitud = urllib.request.Request(f"http://{direccion}{ruta}")
    token = base64.b64encode(f"{ROS_USUARIO}:{ROS_CLAVE}".encode()).decode()
    solicitud.add_header("Authorization", f"Basic {token}")
    try:
        with urllib.request.urlopen(solicitud, timeout=8) as respuesta:
            return json.load(respuesta)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise ErrorDocker(f"{nodo} {ruta}: {exc}") from exc


def _intentar(nodo: str, ruta: str):
    try:
        return ros_get(nodo, ruta)
    except ErrorDocker as exc:
        print(f"sin datos {exc}", flush=True)
        return None


def _ospf_normal(filas) -> dict | None:
    if not isinstance(filas, list):
        return None
    vecinos: dict[str, list] = {}
    for fila in filas:
        if not isinstance(fila, dict):
            continue
        identificador = str(fila.get("router-id") or "")
        estado = str(fila.get("state") or "")
        segundos = segundos_ros(fila.get("adjacency"))
        interfaz = str(fila.get("interface") or "").split("@", 1)[0]
        vecinos.setdefault(identificador, []).append(
            {
                "ifaceName": interfaz,
                "converged": "Full" if estado == "Full" else estado,
                "state": estado,
                "upTimeInMsec": None if segundos is None else segundos * 1000,
            }
        )
    return {"neighbors": vecinos}


def _ldp_normal(filas) -> dict | None:
    """7.24.5 no trae el estado OPERATIONAL ni el uptime de LDP.

    Un vecino con transporte y ``inactive=false`` se trata como
    operativo. Si el menú no responde, la fila queda en sin datos.
    """
    if not isinstance(filas, list):
        return None
    vecinos = []
    for fila in filas:
        if not isinstance(fila, dict):
            continue
        identificador = str(fila.get("peer") or "").split(":", 1)[0]
        operativo = str(fila.get("inactive")) == "false" and bool(identificador)
        vecinos.append(
            {
                "neighborId": identificador,
                "state": "OPERATIONAL" if operativo else "NON-OPERATIONAL",
                "upTime": None,
            }
        )
    return {"neighbors": vecinos}


def _bfd_normal(filas):
    if not isinstance(filas, list):
        return None
    pares = []
    for fila in filas:
        if not isinstance(fila, dict):
            continue
        remoto = str(fila.get("remote-address") or "")
        direccion, _, interfaz = remoto.partition("%")
        arriba = str(fila.get("state")) == "up" or str(fila.get("up")) == "true"
        pares.append(
            {
                "peer": direccion,
                "interface": interfaz.split("@", 1)[0],
                "status": "up" if arriba else str(fila.get("state") or "down"),
                "uptime": segundos_ros(fila.get("uptime")),
            }
        )
    return pares


def _bgp_normal(sesiones, familia: str, tabla: str | None = None) -> dict | None:
    if not isinstance(sesiones, list):
        return None
    pares = {}
    for sesion in sesiones:
        if not isinstance(sesion, dict):
            continue
        if str(sesion.get("local.afi")) != familia:
            continue
        if tabla is not None and str(sesion.get("routing-table")) != tabla:
            continue
        direccion = str(sesion.get("remote.address") or "").split("@", 1)[0]
        segundos = segundos_ros(sesion.get("uptime"))
        try:
            prefijos = int(sesion.get("prefix-count"))
        except (TypeError, ValueError):
            prefijos = None
        candidato = {
            "state": "Established" if str(sesion.get("established")) == "true" else "no establecida",
            "pfxRcd": prefijos,
            "peerUptimeMsec": None if segundos is None else segundos * 1000,
            "remoteAs": str(sesion.get("remote.as") or ""),
        }
        previo = pares.get(direccion)
        if previo and previo["state"] == "Established" and candidato["state"] != "Established":
            continue
        pares[direccion] = candidato
    return {"peers": pares}


def _etiqueta_transporte(reenvios, salto: str) -> str | None:
    if not isinstance(reenvios, list):
        return None
    for fila in reenvios:
        if str(fila.get("prefix")) not in (salto, f"{salto}/32"):
            continue
        if str(fila.get("ldp")) not in ("true", "True"):
            continue
        encontrado = re.search(r"label=([^;]+)", str(fila.get("nexthops") or ""))
        if encontrado:
            return encontrado.group(1).strip()
    return None


def _ruta_loopback(rutas) -> dict | None:
    if not isinstance(rutas, list):
        return None
    elegida = None
    for ruta in rutas:
        if (
            ruta.get("dst-address") == OBJETIVO
            and ruta.get("routing-table") == "main"
            and ruta.get("belongs-to") == "core"
        ):
            elegida = ruta
            break
    if elegida is None:
        return {OBJETIVO: []}
    puerta = str(elegida.get("gateway") or "")
    direccion, _, interfaz = puerta.partition("%")
    try:
        metrica = int(elegida.get("ospf.metric"))
    except (TypeError, ValueError):
        metrica = None
    return {
        OBJETIVO: [
            {
                "selected": True,
                "metric": metrica,
                "nexthops": [
                    {"fib": True, "active": True, "ip": direccion, "interfaceName": interfaz}
                ],
            }
        ]
    }


def _ruta_vrf(rutas, reenvios, vrf: str) -> dict | None:
    if not isinstance(rutas, list):
        return None
    elegida = None
    for ruta in rutas:
        if (
            ruta.get("dst-address") == PREFIJO_VRF
            and ruta.get("routing-table") == vrf
            and "import" in str(ruta.get("belongs-to") or "")
        ):
            elegida = ruta
            break
    if elegida is None:
        return {PREFIJO_VRF: []}
    salto = str(elegida.get("gateway") or "")
    inmediata = str(elegida.get("immediate-gw") or "")
    direccion, _, interfaz = inmediata.partition("%")
    vpn = str(elegida.get("label") or "")
    transporte = _etiqueta_transporte(reenvios, salto)
    etiquetas = []
    if transporte and transporte not in ("impl-null", "3"):
        etiquetas.append(transporte)
    if vpn:
        etiquetas.append(vpn)
    return {
        PREFIJO_VRF: [
            {
                "selected": True,
                "uptime": None,
                "nexthops": [
                    {
                        "fib": True,
                        "active": True,
                        "ip": direccion,
                        "interfaceName": interfaz,
                        "labels": etiquetas,
                    },
                    {"recursive": True, "ip": salto, "labels": [vpn] if vpn else []},
                ],
            }
        ]
    }


def leer_router(nodo: str) -> dict:
    ospf = _intentar(nodo, "/rest/routing/ospf/neighbor")
    ldp = _intentar(nodo, "/rest/mpls/ldp/neighbor")
    bfd = _intentar(nodo, "/rest/routing/bfd/session")
    if ospf is None and ldp is None and bfd is None:
        raise ErrorDocker(f"{nodo} no respondió a REST")
    leido = {
        "OSPF": _ospf_normal(ospf),
        "LDP": _ldp_normal(ldp),
        "BFD": _bfd_normal(bfd),
    }
    if nodo in ("pe1", "pe2"):
        sesiones = _intentar(nodo, "/rest/routing/bgp/session")
        leido["CUST"] = _bgp_normal(sesiones, "ip", "CUST")
        leido["CUSTB"] = _bgp_normal(sesiones, "ip", "CUST_B")
        if nodo == "pe1":
            rutas = _intentar(nodo, "/rest/routing/route")
            reenvios = _intentar(nodo, "/rest/mpls/forwarding-table")
            leido["RUTA"] = _ruta_loopback(rutas)
            leido["VPN"] = _bgp_normal(sesiones, "vpnv4")
            leido["RUTA_CUST"] = _ruta_vrf(rutas, reenvios, "CUST")
            leido["RUTA_CUSTB"] = _ruta_vrf(rutas, reenvios, "CUST_B")
    return leido


def leer_contadores() -> dict:
    """Lee RX y TX en un solo extremo de cada enlace del núcleo."""
    por_nodo: dict[str, list[tuple[str, str, str, str]]] = {}
    for nodo, veth, enlace, extremo, interfaz in MEDICION:
        por_nodo.setdefault(nodo, []).append((veth, enlace, extremo, interfaz))
    valores: dict[str, dict] = {}
    for nodo, filas in por_nodo.items():
        try:
            texto = ejecutar(nodo, ["sh", "-c", guion_contadores([fila[0] for fila in filas])])
            partes = secciones(texto)
        except (ErrorDocker, OSError, socket.timeout):
            partes = {}
        for veth, enlace, extremo, interfaz in filas:
            rx = partes.get(f"{veth.upper()}RX", "").strip()
            tx = partes.get(f"{veth.upper()}TX", "").strip()
            if rx.isdigit() and tx.isdigit():
                valores[enlace] = {
                    "ok": True,
                    "rx": int(rx),
                    "tx": int(tx),
                    "extremo": extremo,
                    "interfaz": interfaz,
                }
            else:
                valores[enlace] = {"ok": False, "extremo": extremo, "interfaz": interfaz}
    valores["cuando"] = time.time()
    return valores


def _trabajo(clave: str, funcion):
    try:
        return clave, True, funcion()
    except (ErrorDocker, OSError, socket.timeout, KeyError, ValueError, json.JSONDecodeError) as exc:
        return clave, False, str(exc)


def recolectar() -> None:
    inicio = time.monotonic()
    trabajos = {
        "sonda-a": lambda: leer_sonda("pc-a", "A"),
        "sonda-b": lambda: leer_sonda("pc-b", "B"),
        "pe1": lambda: leer_router("pe1"),
        "pe2": lambda: leer_router("pe2"),
        "p": lambda: leer_router("p"),
        "p2": lambda: leer_router("p2"),
        "contadores": leer_contadores,
    }
    with ThreadPoolExecutor(max_workers=len(trabajos)) as pool:
        resultados = list(pool.map(lambda item: _trabajo(item[0], item[1]), trabajos.items()))
    for clave, ok, valor in resultados:
        if clave in ("pe1", "pe2", "p", "p2") and ok:
            MEMORIA[clave].actualizar(True, valor)
        elif clave in ("pe1", "pe2", "p", "p2"):
            MEMORIA[clave].actualizar(False, None)
            print(f"falla {clave}: {valor}", flush=True)
        elif ok:
            MEMORIA[clave].actualizar(True, valor)
        else:
            MEMORIA[clave].actualizar(False, None)
            print(f"falla {clave}: {valor}", flush=True)
    pe1 = MEMORIA["pe1"].valor
    if pe1 and isinstance(pe1.get("RUTA"), dict):
        camino = clasificar_ruta(pe1["RUTA"])
        camino["cuando"] = time.time()
        MEMORIA["camino"].actualizar(True, camino)
    else:
        MEMORIA["camino"].actualizar(False, None)
    p1 = MEMORIA["p"].valor
    if p1 and p1.get("BFD") is not None:
        bfd = clasificar_bfd(p1["BFD"])
        bfd["cuando"] = time.time()
        MEMORIA["bfd"].actualizar(True, bfd)
    else:
        MEMORIA["bfd"].actualizar(False, None)
    LISTO["ok"] = True
    cuerpo = renderizar()
    with CANDADO:
        TEXTO["cuerpo"] = cuerpo
    a = MEMORIA["sonda-a"].valor
    b = MEMORIA["sonda-b"].valor
    camino = MEMORIA["camino"].valor
    bfd = MEMORIA["bfd"].valor
    print(
        "muestra A={a} B={b} camino={c} bfd={d} en {t:.1f}s".format(
            a=None if not a else a["estado"],
            b=None if not b else b["estado"],
            c=None if not camino else camino["clase"],
            d=None if not bfd else bfd["estado"],
            t=time.monotonic() - inicio,
        ),
        flush=True,
    )


def escapar(valor: str) -> str:
    return valor.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def numero(valor) -> str:
    if isinstance(valor, int):
        return str(valor)
    texto = f"{valor:.6f}".rstrip("0").rstrip(".")
    return texto or "0"


class Grupo:
    def __init__(self, nombre: str, tipo: str, ayuda: str) -> None:
        self.nombre = nombre
        self.tipo = tipo
        self.ayuda = ayuda
        self.muestras: list[tuple[dict, object]] = []

    def add(self, valor, **etiquetas: str) -> None:
        self.muestras.append((etiquetas, valor))

    def emitir(self) -> str:
        if not self.muestras:
            return ""
        lineas = [f"# HELP {self.nombre} {self.ayuda}", f"# TYPE {self.nombre} {self.tipo}"]
        for etiquetas, valor in self.muestras:
            if etiquetas:
                cuerpo = ",".join(f'{clave}="{escapar(texto)}"' for clave, texto in etiquetas.items())
                lineas.append(f"{self.nombre}{{{cuerpo}}} {numero(valor)}")
            else:
                lineas.append(f"{self.nombre} {numero(valor)}")
        return "\n".join(lineas) + "\n"


def _sumar_sesion(grupos: dict, fila: dict, ahora: float) -> None:
    etiqueta = {
        "protocolo": fila["protocolo"],
        "router": fila["router"],
        "vecino": fila["vecino"],
        "interfaz": fila["interfaz"],
        "vrf": fila["vrf"],
        "estado": fila["estado"],
        "as_remoto": fila["as_remoto"],
        "atencion": fila["atencion"],
        "inventario": fila["inventario"],
        "clave": fila["clave"],
    }
    grupos["l3vpn_sesion_estado"].add(fila["valor"], **etiqueta)
    comun = {
        "clave": fila["clave"],
        "protocolo": fila["protocolo"],
        "router": fila["router"],
        "vrf": fila["vrf"],
    }
    desde = RELOJ.desde(("sesion", fila["clave"]), fila["valor"], ahora)
    grupos["l3vpn_sesion_observado_desde_seconds"].add(desde, **comun)
    if fila["segundos"] is not None:
        grupos["l3vpn_sesion_segundos"].add(fila["segundos"], **comun)
    if fila["prefijos"] is not None:
        grupos["l3vpn_sesion_prefijos"].add(fila["prefijos"], **comun)
    if fila["protocolo"] == "OSPF":
        grupos["l3vpn_ospf_vecino"].add(
            fila["valor"],
            router=fila["router"],
            vecino=fila["vecino"],
            interfaz=fila["interfaz"],
            estado=fila["estado"],
            inventario=fila["inventario"],
        )
    elif fila["protocolo"] == "LDP":
        grupos["l3vpn_ldp_sesion"].add(
            fila["valor"],
            router=fila["router"],
            vecino=fila["vecino"],
            estado=fila["estado"],
            inventario=fila["inventario"],
        )
    elif fila["protocolo"] == "VPNv4":
        grupos["l3vpn_vpnv4_sesion"].add(
            fila["valor"],
            sesion=fila["vecino"],
            estado=fila["estado"],
            inventario=fila["inventario"],
        )
    elif fila["protocolo"] == "eBGP":
        grupos["l3vpn_ebgp_sesion"].add(
            fila["valor"],
            pe=fila["router"],
            vecino=fila["vecino"],
            vrf=fila["vrf"],
            estado=fila["estado"],
            inventario=fila["inventario"],
        )


def renderizar() -> str:
    ahora = time.time()
    grupos = [
        Grupo("l3vpn_collector_up", "gauge", "1 mientras este proceso responde al scrape."),
        Grupo("l3vpn_intervalo_segundos", "gauge", "Segundos entre pasadas del colector."),
        Grupo(
            "l3vpn_collector_muestra_timestamp_seconds",
            "gauge",
            "Instante Unix de la última pasada que terminó.",
        ),
        Grupo(
            "l3vpn_servicio_estado",
            "gauge",
            "1 disponible, 0 sin respuesta, 2 empresa incorrecta. Ausente: sin datos.",
        ),
        Grupo("l3vpn_servicio_latencia_segundos", "gauge", "Latencia HTTP de /salud cuando hubo respuesta."),
        Grupo("l3vpn_servicio_muestra_timestamp_seconds", "gauge", "Instante Unix de la sonda de esa empresa."),
        Grupo(
            "l3vpn_camino_estado",
            "gauge",
            "1 principal, 2 respaldo, 3 otro camino, 0 sin ruta. Ausente: sin datos.",
        ),
        Grupo("l3vpn_camino_metrica", "gauge", "Métrica OSPF instalada en PE1 hacia PE2."),
        Grupo("l3vpn_camino_muestra_timestamp_seconds", "gauge", "Instante Unix de la lectura de ruta en PE1."),
        Grupo("l3vpn_bfd_estado", "gauge", "1 si el BFD P1–P2 está up, 0 si está caído o ausente."),
        Grupo("l3vpn_bfd_muestra_timestamp_seconds", "gauge", "Instante Unix de la lectura BFD en P1."),
        Grupo(
            "l3vpn_enlace_bytes_total",
            "counter",
            "Contador del kernel en un solo extremo del enlace. sentido=rx o tx. No se suma el otro extremo.",
        ),
        Grupo("l3vpn_enlace_medicion", "gauge", "1 si ese extremo publicó contadores, 0 si no hay medición."),
        Grupo(
            "l3vpn_enlace_vista",
            "gauge",
            "0 sin datos, 1 caído, 2 disponible fuera del camino, 3 en camino por el salto instalado, 4 tramo inferido.",
        ),
        Grupo(
            "l3vpn_enlace_papel",
            "gauge",
            "0 sin datos, 1 sin ruta, 2 fuera del camino, 3 principal, 4 respaldo, 5 otro, 6 a 8 el mismo papel inferido.",
        ),
        Grupo(
            "l3vpn_ospf_vecino",
            "gauge",
            "1 Full, 0 vista y no Full, 2 vecino ausente, 3 sin datos. inventario=si entra en el denominador.",
        ),
        Grupo("l3vpn_ldp_sesion", "gauge", "1 OPERATIONAL, 0 vista y no operativa, 2 ausente, 3 sin datos."),
        Grupo("l3vpn_vpnv4_sesion", "gauge", "1 Established vista desde PE1, 2 ausente, 3 sin datos."),
        Grupo("l3vpn_ebgp_sesion", "gauge", "1 Established, 0 no establecida, 2 ausente, 3 sin datos."),
        Grupo("l3vpn_detalle_muestra_timestamp_seconds", "gauge", "Instante Unix de la lectura de vecindades."),
        Grupo("l3vpn_sesion_estado", "gauge", "Fila de detalle. 1 operativa, 0 no operativa, 2 ausente, 3 sin datos."),
        Grupo("l3vpn_sesion_segundos", "gauge", "Tiempo que publica RouterOS en el estado actual, en segundos, cuando existe."),
        Grupo(
            "l3vpn_sesion_observado_desde_seconds",
            "gauge",
            "Instante Unix en que este proceso vio por primera vez el valor actual. Un reinicio lo olvida.",
        ),
        Grupo("l3vpn_sesion_prefijos", "gauge", "Prefijos recibidos, solo en VPNv4 y eBGP."),
        Grupo("l3vpn_enlace_estado", "gauge", "1 si los dos OSPF del enlace están en Full, 0 si alguno no, 3 sin datos."),
        Grupo(
            "l3vpn_enlace_en_camino",
            "gauge",
            "1 si la ruta instalada en PE1 usa ese enlace. origen=instalado, inferido o no.",
        ),
        Grupo("l3vpn_vrf_ruta", "gauge", "1 ruta instalada, 2 ausente, 3 sin datos. Las etiquetas salen de RouterOS."),
        Grupo("l3vpn_vrf_ruta_segundos", "gauge", "Tiempo de la ruta de la VRF, en segundos, cuando RouterOS lo publica."),
        Grupo("l3vpn_servicio_observado_desde_seconds", "gauge", "Instante en que este proceso vio el estado actual de la sonda."),
        Grupo("l3vpn_camino_observado_desde_seconds", "gauge", "Instante en que este proceso vio la clase actual del camino."),
        Grupo("l3vpn_bfd_observado_desde_seconds", "gauge", "Instante en que este proceso vio el estado actual del BFD P1–P2."),
        Grupo("l3vpn_vm_cpu_porcentaje", "gauge", "Ocupación de la VM. 100 es todos los núcleos ocupados."),
        Grupo("l3vpn_vm_memoria_mib", "gauge", "Memoria de la VM en uso, MemTotal menos MemAvailable, en MiB."),
        Grupo("l3vpn_vm_memoria_total_mib", "gauge", "MemTotal de la VM, en MiB."),
        Grupo(
            "l3vpn_contenedor_cpu_porcentaje",
            "gauge",
            "CPU del contenedor al estilo docker stats. 100 es un núcleo completo.",
        ),
        Grupo("l3vpn_contenedor_memoria_mib", "gauge", "Memoria del contenedor en MiB, sin la caché inactiva si Docker la informa."),
        Grupo("l3vpn_recursos_muestra_timestamp_seconds", "gauge", "Instante Unix de la pasada de recursos."),
    ]
    por_nombre = {grupo.nombre: grupo for grupo in grupos}
    por_nombre["l3vpn_collector_up"].add(1)
    if not LISTO["ok"]:
        return "".join(grupo.emitir() for grupo in grupos)
    por_nombre["l3vpn_intervalo_segundos"].add(INTERVALO)
    por_nombre["l3vpn_collector_muestra_timestamp_seconds"].add(int(ahora))
    for empresa, clave in (("A", "sonda-a"), ("B", "sonda-b")):
        sonda = MEMORIA[clave].valor
        if not sonda:
            continue
        por_nombre["l3vpn_servicio_estado"].add(sonda["estado"], empresa=empresa)
        por_nombre["l3vpn_servicio_muestra_timestamp_seconds"].add(int(sonda["cuando"]), empresa=empresa)
        por_nombre["l3vpn_servicio_observado_desde_seconds"].add(
            RELOJ.desde(("sonda", empresa), sonda["estado"], ahora),
            empresa=empresa,
        )
        if sonda["latencia"] is not None:
            por_nombre["l3vpn_servicio_latencia_segundos"].add(sonda["latencia"], empresa=empresa)
    camino = MEMORIA["camino"].valor
    if camino:
        por_nombre["l3vpn_camino_estado"].add(
            camino["clase"],
            siguiente_salto=camino["salto"],
            interfaz=camino["interfaz"],
            extremo=camino["extremo"],
        )
        if camino["metrica"] is not None:
            por_nombre["l3vpn_camino_metrica"].add(camino["metrica"])
        por_nombre["l3vpn_camino_muestra_timestamp_seconds"].add(int(camino["cuando"]))
        por_nombre["l3vpn_camino_observado_desde_seconds"].add(
            RELOJ.desde(("camino",), camino["clase"], ahora)
        )
    bfd = MEMORIA["bfd"].valor
    if bfd:
        por_nombre["l3vpn_bfd_estado"].add(bfd["estado"], enlace="P1 — P2", peer="10.0.24.1", interfaz="ether4")
        por_nombre["l3vpn_bfd_muestra_timestamp_seconds"].add(int(bfd["cuando"]))
        por_nombre["l3vpn_bfd_observado_desde_seconds"].add(RELOJ.desde(("bfd",), bfd["estado"], ahora))
    contadores = MEMORIA["contadores"].valor if isinstance(MEMORIA["contadores"].valor, dict) else {}
    for _nodo, _veth, enlace, extremo, interfaz in MEDICION:
        dato = contadores.get(enlace)
        ok = isinstance(dato, dict) and dato.get("ok")
        por_nombre["l3vpn_enlace_medicion"].add(
            1 if ok else 0, enlace=enlace, extremo=extremo, interfaz=interfaz
        )
        if ok:
            por_nombre["l3vpn_enlace_bytes_total"].add(
                dato["rx"], enlace=enlace, extremo=extremo, interfaz=interfaz, sentido="rx"
            )
            por_nombre["l3vpn_enlace_bytes_total"].add(
                dato["tx"], enlace=enlace, extremo=extremo, interfaz=interfaz, sentido="tx"
            )
    filas: list[dict] = []
    for nodo in ("pe1", "pe2", "p", "p2"):
        filas.extend(sesiones_de(nodo, MEMORIA[nodo].valor))
    for fila in filas:
        _sumar_sesion(por_nombre, fila, ahora)
    if filas:
        por_nombre["l3vpn_detalle_muestra_timestamp_seconds"].add(int(ahora))
    activos = enlaces_del_camino(camino if isinstance(camino, dict) else None)
    camino_conocido = camino if isinstance(camino, dict) else None
    for nombre, papel, trafico, extremos in ENLACES_NUCLEO:
        estado = estado_enlace(filas, extremos)
        origen = origen_del_enlace(camino_conocido, nombre)
        por_nombre["l3vpn_enlace_estado"].add(estado, enlace=nombre, papel=papel, trafico=trafico)
        if camino_conocido is not None:
            por_nombre["l3vpn_enlace_en_camino"].add(
                1 if nombre in activos else 0, enlace=nombre, origen=origen
            )
        por_nombre["l3vpn_enlace_vista"].add(vista_enlace(estado, origen), enlace=nombre, origen=origen)
        por_nombre["l3vpn_enlace_papel"].add(papel_enlace(camino_conocido, nombre), enlace=nombre)
    pe1 = MEMORIA["pe1"].valor
    for marca, tabla, vrf in (
        ("RUTA_CUST", "CUST", "CUST · empresa A"),
        ("RUTA_CUSTB", "CUST_B", "CUST_B · empresa B"),
    ):
        doc = None if not pe1 else pe1.get(marca)
        ruta = interpretar_ruta_vrf(doc, tabla)
        por_nombre["l3vpn_vrf_ruta"].add(
            ruta["valor"],
            vrf=vrf,
            prefijo=PREFIJO_VRF,
            siguiente_salto=str(ruta["siguiente_salto"]),
            interfaz=str(ruta["interfaz"]),
            etiqueta_transporte=str(ruta["etiqueta_transporte"]),
            etiqueta_vpn=str(ruta["etiqueta_vpn"]),
            salto_bgp=str(ruta["salto_bgp"]),
            estado=ruta["estado"],
        )
        if ruta["segundos"] is not None:
            por_nombre["l3vpn_vrf_ruta_segundos"].add(ruta["segundos"], vrf=vrf)
    with RECURSOS_CANDADO:
        recursos = dict(RECURSOS)
    if recursos.get("cuando"):
        por_nombre["l3vpn_recursos_muestra_timestamp_seconds"].add(int(recursos["cuando"]))
        if recursos.get("vm_cpu") is not None:
            por_nombre["l3vpn_vm_cpu_porcentaje"].add(recursos["vm_cpu"])
        if recursos.get("vm_mem") is not None:
            por_nombre["l3vpn_vm_memoria_mib"].add(recursos["vm_mem"])
        if recursos.get("vm_total") is not None:
            por_nombre["l3vpn_vm_memoria_total_mib"].add(recursos["vm_total"])
        for contenedor in recursos.get("contenedores") or []:
            etiquetas = {
                "contenedor": contenedor["contenedor"],
                "grupo": contenedor["grupo"],
                "papel": contenedor["papel"],
            }
            if contenedor.get("cpu") is not None:
                por_nombre["l3vpn_contenedor_cpu_porcentaje"].add(contenedor["cpu"], **etiquetas)
            if contenedor.get("memoria") is not None:
                por_nombre["l3vpn_contenedor_memoria_mib"].add(contenedor["memoria"], **etiquetas)
    return "".join(grupo.emitir() for grupo in grupos)


class Manejador(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/metrics":
            self.send_error(404)
            return
        with CANDADO:
            cuerpo = TEXTO["cuerpo"].encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, formato: str, *args) -> None:
        return


def _papel_contenedor(nombre: str):
    base = nombre.lstrip("/")
    if base.startswith(f"{PREFIJO}-"):
        nodo = base[len(PREFIJO) + 1 :]
        if nodo in ("pc-a", "pc-b", "srv-a", "srv-b"):
            return "aplicacion", nodo.upper()
        return "router", {"ce1": "CE1", "ce2": "CE2", "ce-b1": "CE-B1", "ce-b2": "CE-B2"}.get(
            nodo, NOMBRE_NODO.get(nodo, nodo)
        )
    if base.startswith("mpls-nos-observabilidad-"):
        servicio = base[len("mpls-nos-observabilidad-") :].rsplit("-", 1)[0]
        nombres = {"grafana": "Grafana", "prometheus": "Prometheus", "colector": "Colector"}
        return "monitoreo", nombres.get(servicio, servicio)
    return None


def _cpu_contenedor(doc: dict):
    """Porcentaje como docker stats: 100 equivale a un núcleo."""
    cpu = doc.get("cpu_stats") or {}
    previo = doc.get("precpu_stats") or {}
    uso = (cpu.get("cpu_usage") or {}).get("total_usage")
    uso_prev = (previo.get("cpu_usage") or {}).get("total_usage")
    sistema = cpu.get("system_cpu_usage")
    sistema_prev = previo.get("system_cpu_usage")
    nucleos = cpu.get("online_cpus") or len((cpu.get("cpu_usage") or {}).get("percpu_usage") or []) or 1
    if None in (uso, uso_prev, sistema, sistema_prev):
        return None
    if sistema <= sistema_prev:
        return None
    return round((uso - uso_prev) / (sistema - sistema_prev) * nucleos * 100, 2)


def _memoria_contenedor(doc: dict):
    memoria = doc.get("memory_stats") or {}
    uso = memoria.get("usage")
    if uso is None:
        return None
    stats = memoria.get("stats") or {}
    cache = stats.get("inactive_file", stats.get("total_inactive_file", 0)) or 0
    return round(max(0, uso - cache) / 1048576, 1)


def _leer_vm() -> dict:
    """CPU y memoria del sistema invitado. 100 % de CPU es todos los núcleos."""
    salida = {}
    try:
        partes = open("/host/proc/stat", encoding="utf-8").readline().split()[1:]
        numeros = [int(parte) for parte in partes]
        total = sum(numeros)
        idle = numeros[3]
        if _VM_PREV["total"] is not None and total > _VM_PREV["total"]:
            delta = total - _VM_PREV["total"]
            salida["vm_cpu"] = round(100 * (1 - (idle - _VM_PREV["idle"]) / delta), 2)
        _VM_PREV["total"] = total
        _VM_PREV["idle"] = idle
    except (OSError, IndexError, ValueError):
        pass
    try:
        datos = {}
        for linea in open("/host/proc/meminfo", encoding="utf-8"):
            clave, _, resto = linea.partition(":")
            datos[clave] = int(resto.strip().split()[0])
        total = datos["MemTotal"] / 1024
        libre = datos.get("MemAvailable", datos.get("MemFree", 0)) / 1024
        salida["vm_mem"] = round(total - libre, 1)
        salida["vm_total"] = round(total, 1)
    except (OSError, KeyError, ValueError, IndexError):
        pass
    return salida


def _leer_contenedores() -> list[dict]:
    estado, cuerpo = _peticion("GET", "/containers/json", None)
    if estado >= 300:
        return []
    filas = []
    for item in json.loads(cuerpo):
        nombre = (item.get("Names") or ["/"])[0]
        papel = _papel_contenedor(nombre)
        if papel is None:
            continue
        try:
            codigo, stats = _peticion("GET", f"/containers/{item['Id']}/stats?stream=false", None)
            doc = json.loads(stats) if codigo < 300 else {}
        except (ErrorDocker, OSError, json.JSONDecodeError, socket.timeout):
            doc = {}
        grupo, titulo = papel
        filas.append(
            {
                "contenedor": titulo,
                "grupo": grupo,
                "papel": titulo,
                "cpu": _cpu_contenedor(doc),
                "memoria": _memoria_contenedor(doc),
            }
        )
    return filas


def tomar_recursos() -> None:
    vm = _leer_vm()
    try:
        contenedores = _leer_contenedores()
    except (ErrorDocker, OSError, json.JSONDecodeError, socket.timeout):
        contenedores = []
    with RECURSOS_CANDADO:
        RECURSOS["cuando"] = time.time()
        RECURSOS["vm_cpu"] = vm.get("vm_cpu")
        RECURSOS["vm_mem"] = vm.get("vm_mem")
        RECURSOS["vm_total"] = vm.get("vm_total")
        RECURSOS["contenedores"] = contenedores


def _bucle_recursos() -> None:
    time.sleep(3)
    while True:
        started = time.monotonic()
        try:
            tomar_recursos()
        except Exception:
            traceback.print_exc()
        time.sleep(max(0, INTERVALO_RECURSOS - (time.monotonic() - started)))


def servir() -> None:
    TEXTO["cuerpo"] = (
        "# HELP l3vpn_collector_up 1 mientras este proceso responde al scrape.\n"
        "# TYPE l3vpn_collector_up gauge\n"
        "l3vpn_collector_up 1\n"
    )
    hilo = threading.Thread(target=_bucle, name="recoleccion", daemon=True)
    hilo.start()
    threading.Thread(target=_bucle_recursos, name="recursos", daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PUERTO), Manejador).serve_forever()


def _bucle() -> None:
    while True:
        started = time.monotonic()
        try:
            recolectar()
        except Exception:
            traceback.print_exc()
        time.sleep(max(0, INTERVALO - (time.monotonic() - started)))


def main() -> None:
    if "--una-vez" in sys.argv:
        recolectar()
        sys.stdout.write(TEXTO["cuerpo"])
        return
    servir()


if __name__ == "__main__":
    main()

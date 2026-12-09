"""Baja o sube interfaces CHR del laboratorio por la API REST.

La comunidad SNMP es de solo lectura, así que el cambio no va por SNMP.
ether1 y el loopback son la gestión y este módulo no los toca.
No restaura solo: el enlace sigue apagado hasta un subir explícito.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request

from inventory import Inventario, Nodo


def _excluida(nombre: str) -> bool:
    """Gestión y loopback. La misma regla que link_monitor.interfaz_excluida."""
    base = nombre.strip().lower().split("/")[-1]
    return base in {"ether1", "lo", "loopback"} or base.startswith("loopback")

USO = """\
Uso:
  bash scripts/enlace.sh lista
  bash scripts/enlace.sh bajar pe1 ether3
  bash scripts/enlace.sh subir pe1 ether3
  bash scripts/enlace.sh bajar p:ether2--pe1:ether3
  bash scripts/enlace.sh subir p:ether2--pe1:ether3

Un nodo y una interfaz tocan solo ese puerto.
Un identificador de enlace toca cada extremo CHR. No toca ether1.
"""


class ControlError(Exception):
    """El objetivo no es un puerto del laboratorio o el CHR no aceptó el cambio."""


def resolver(inventario: Inventario, partes: list[str]) -> list[tuple[Nodo, str]]:
    """Devuelve los (nodo, interfaz) CHR que corresponden al objetivo."""
    if len(partes) == 1 and "--" in partes[0]:
        enlace = next((item for item in inventario.enlaces if item.identificador == partes[0]), None)
        if enlace is None:
            raise ControlError(f"Enlace desconocido: {partes[0]}")
        pares = []
        for extremo in (enlace.extremo_a, enlace.extremo_b):
            nodo = inventario.nodos[extremo.nodo]
            if _excluida(extremo.interfaz):
                continue
            if nodo.admite_snmp and nodo.direccion_gestion:
                pares.append((nodo, extremo.interfaz))
        pares.sort(key=lambda item: (item[0].nombre, item[1]))
        if not pares:
            raise ControlError("Ese enlace no tiene un extremo CHR controlable")
        return pares
    if len(partes) == 1 and ":" in partes[0]:
        nodo, interfaz = partes[0].split(":", 1)
        return [_uno(inventario, nodo, interfaz)]
    if len(partes) == 2:
        return [_uno(inventario, partes[0], partes[1])]
    raise ControlError(USO.strip())


def _uno(inventario: Inventario, nombre: str, interfaz: str) -> tuple[Nodo, str]:
    interfaz = interfaz.strip()
    nombre = nombre.strip()
    if _excluida(interfaz):
        raise ControlError(f"{nombre} {interfaz} es gestión o loopback y no se toca")
    nodo = inventario.nodos.get(nombre)
    if nodo is None:
        raise ControlError(f"Nodo desconocido: {nombre}")
    if not nodo.admite_snmp or not nodo.direccion_gestion:
        raise ControlError(f"{nombre} no es un CHR con dirección de gestión")
    if interfaz not in inventario.interfaces_de(nombre):
        raise ControlError(f"{nombre} no tiene {interfaz} en la topología")
    return nodo, interfaz


def listar(inventario: Inventario) -> list[str]:
    lineas = []
    for enlace in inventario.enlaces:
        try:
            pares = resolver(inventario, [enlace.identificador])
        except ControlError:
            continue
        extremos = ", ".join(f"{nodo.nombre} {interfaz}" for nodo, interfaz in pares)
        lineas.append(f"{enlace.identificador}  ->  {extremos}")
    return lineas


def aplicar(
    inventario: Inventario,
    partes: list[str],
    deshabilitar: bool,
    usuario: str,
    clave: str,
    abrir=urllib.request.urlopen,
) -> list[str]:
    """Deshabilita o habilita los puertos del objetivo. Devuelve lo que cambió."""
    pares = resolver(inventario, partes)
    hechos: list[str] = []
    verbo = "apagada" if deshabilitar else "encendida"
    try:
        for nodo, interfaz in pares:
            _pedir(nodo.direccion_gestion or "", interfaz, deshabilitar, usuario, clave, abrir)
            hechos.append(f"{nodo.nombre} {interfaz} {verbo}")
    except ControlError as exc:
        if hechos:
            raise ControlError(f"{exc}. Ya quedó: {', '.join(hechos)}") from exc
        raise
    return hechos


def _pedir(ip: str, interfaz: str, deshabilitar: bool, usuario: str, clave: str, abrir) -> None:
    cuerpo = json.dumps(
        {"numbers": interfaz, "disabled": "true" if deshabilitar else "false"}
    ).encode()
    token = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
    solicitud = urllib.request.Request(
        f"http://{ip}/rest/interface/set",
        data=cuerpo,
        method="POST",
        headers={
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with abrir(solicitud, timeout=8) as respuesta:
            respuesta.read()
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode(errors="replace")[:180]
        raise ControlError(f"{ip} {interfaz}: REST {exc.code} {detalle}") from exc
    except urllib.error.URLError as exc:
        raise ControlError(f"{ip} {interfaz}: sin respuesta ({exc.reason})") from exc


def main(argv: list[str] | None = None) -> int:
    import os
    import sys
    from pathlib import Path

    from inventory import cargar_inventario

    argumentos = list(sys.argv[1:] if argv is None else argv)
    if not argumentos or argumentos[0] in {"-h", "--help"}:
        print(USO.strip())
        return 0 if argumentos else 2
    raiz = Path(__file__).resolve().parent.parent
    ruta_entorno = os.environ.get("NMS_TOPOLOGIA") or ""
    ruta = ruta_entorno if ruta_entorno and Path(ruta_entorno).is_file() else str(raiz / "mpls-nos.clab.yml")
    inventario = cargar_inventario(ruta)
    if argumentos[0] == "lista":
        print("\n".join(listar(inventario)))
        return 0
    accion = argumentos[0]
    if accion not in {"bajar", "subir"}:
        print(USO.strip(), file=sys.stderr)
        return 2
    try:
        hechos = aplicar(
            inventario,
            argumentos[1:],
            accion == "bajar",
            os.environ.get("ROS_USUARIO", "admin"),
            os.environ.get("ROS_CLAVE", "admin"),
        )
    except ControlError as exc:
        print(exc, file=sys.stderr)
        return 1
    print("\n".join(hechos))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

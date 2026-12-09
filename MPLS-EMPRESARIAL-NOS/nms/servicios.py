"""Comunicación de cada sede con su servidor.

La sede A llega a srv-a, y la sede B a srv-b, por el núcleo MPLS.
Hay dos caminos en el núcleo. La sonda sale con la IP de la LAN de la sede.
Si ese ping no contesta, el servicio está cortado aunque los puertos sigan arriba.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Servicio:
    identificador: str
    nombre: str
    router: str
    destino: str
    origen: str
    acceso: str
    salida: str
    lan: str
    nucleo: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class ServicioObservado:
    identificador: str
    nombre: str
    cortado: bool
    detalle: str


SERVICIOS = (
    Servicio(
        "a",
        "sede A → srv-a",
        "ce1",
        "10.20.20.10",
        "10.10.10.1",
        "ce1:ether2--pe1:ether2",
        "ce2:ether2--pe2:ether3",
        "ce2:ether3--srv-a:eth1",
        (
            ("p:ether2--pe1:ether3", "p:ether3--pe2:ether2"),
            ("p2:ether4--pe1:ether4", "p2:ether3--pe2:ether4"),
        ),
    ),
    Servicio(
        "b",
        "sede B → srv-b",
        "ce-b1",
        "10.20.20.10",
        "10.10.10.1",
        "ce-b1:ether2--pe1:ether5",
        "ce-b2:ether2--pe2:ether5",
        "ce-b2:ether3--srv-b:eth1",
        (
            ("p:ether2--pe1:ether3", "p:ether3--pe2:ether2"),
            ("p2:ether4--pe1:ether4", "p2:ether3--pe2:ether4"),
        ),
    ),
)


def camino_abierto(estados: dict[str, str], servicio: Servicio) -> bool:
    """True si la sede todavía tiene un camino operativo hasta su servidor."""

    def sano(enlace: str) -> bool:
        return estados.get(enlace) == "UP"

    if not (sano(servicio.acceso) and sano(servicio.salida) and sano(servicio.lan)):
        return False
    return any(all(sano(hop) for hop in ruta) for ruta in servicio.nucleo)


def ping_contesta(cuerpo: str) -> bool | None:
    """True si el ping REST recibió algo. None si la respuesta no se entiende."""
    import json

    try:
        datos = json.loads(cuerpo)
    except json.JSONDecodeError:
        return None
    filas = datos if isinstance(datos, list) else [datos]
    if not filas or not isinstance(filas[0], dict):
        return None
    vistos = False
    for fila in filas:
        if not isinstance(fila, dict):
            continue
        vistos = True
        recibidos = str(fila.get("received") or "0")
        if recibidos.isdigit() and int(recibidos) > 0:
            return True
    return False if vistos else None


def evaluar_servicios(estados: dict[str, str], pings: dict[str, bool | None]) -> list[ServicioObservado]:
    """El ping manda. Si no hubo ping, se usa el camino de la topología."""
    observados = []
    for servicio in SERVICIOS:
        ping = pings.get(servicio.identificador)
        abierto = camino_abierto(estados, servicio)
        if ping is False or (ping is None and not abierto):
            motivo = "el ping de la sede al servidor no contestó" if ping is False else "no queda un camino operativo"
            observados.append(
                ServicioObservado(servicio.identificador, servicio.nombre, True, motivo)
            )
        else:
            observados.append(
                ServicioObservado(servicio.identificador, servicio.nombre, False, "la sede llega al servidor")
            )
    return observados

"""Simulaciones que no apagan el puerto en administración.

Cortar SNMP deja el equipo sin agente: la alerta es corte de comunicación.
Cortar tráfico instala un drop hacia el servidor y los puertos siguen arriba.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request

from control_enlace import ControlError
from inventory import Inventario
from servicios import SERVICIOS, Servicio

COMENTARIO = "nms-sim-corte-{identificador}"


def _cabecera(usuario: str, clave: str) -> dict[str, str]:
    token = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}


def _llamar(ip: str, ruta: str, usuario: str, clave: str, abrir, metodo: str = "GET", cuerpo: dict | None = None) -> str:
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    solicitud = urllib.request.Request(
        f"http://{ip}{ruta}",
        data=datos,
        method=metodo,
        headers=_cabecera(usuario, clave),
    )
    try:
        with abrir(solicitud, timeout=8) as respuesta:
            return respuesta.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode(errors="replace")[:180]
        raise ControlError(f"{ip} {ruta}: REST {exc.code} {detalle}") from exc
    except urllib.error.URLError as exc:
        raise ControlError(f"{ip} {ruta}: sin respuesta ({exc.reason})") from exc


def _router(inventario: Inventario, nombre: str):
    nodo = inventario.nodos.get(nombre)
    if nodo is None or not nodo.admite_snmp or not nodo.direccion_gestion:
        raise ControlError(f"{nombre} no es un CHR con gestión")
    return nodo


def fijar_snmp(inventario: Inventario, nombre: str, activo: bool, usuario: str, clave: str, abrir=urllib.request.urlopen) -> str:
    nodo = _router(inventario, nombre)
    _llamar(
        nodo.direccion_gestion or "",
        "/rest/snmp/set",
        usuario,
        clave,
        abrir,
        "POST",
        {"enabled": "true" if activo else "false"},
    )
    return f"SNMP de {nombre} {'activo' if activo else 'apagado'}"


def _servicio(identificador: str) -> Servicio:
    encontrado = next((item for item in SERVICIOS if item.identificador == identificador), None)
    if encontrado is None:
        raise ControlError(f"Servicio desconocido: {identificador}")
    return encontrado


def cortar_trafico(inventario: Inventario, identificador: str, usuario: str, clave: str, abrir=urllib.request.urlopen) -> str:
    servicio = _servicio(identificador)
    nodo = _router(inventario, servicio.router)
    ip = nodo.direccion_gestion or ""
    comentario = COMENTARIO.format(identificador=servicio.identificador)
    if _reglas(ip, usuario, clave, abrir, comentario):
        return f"el corte de tráfico de {servicio.nombre} ya estaba activo"
    for cadena in ("forward", "output"):
        _llamar(
            ip,
            "/rest/ip/firewall/filter/add",
            usuario,
            clave,
            abrir,
            "POST",
            {
                "chain": cadena,
                "action": "drop",
                "dst-address": servicio.destino,
                "comment": comentario,
            },
        )
    return f"tráfico de {servicio.nombre} cortado sin apagar puertos"


def restaurar_trafico(inventario: Inventario, identificador: str, usuario: str, clave: str, abrir=urllib.request.urlopen) -> str:
    servicio = _servicio(identificador)
    nodo = _router(inventario, servicio.router)
    ip = nodo.direccion_gestion or ""
    comentario = COMENTARIO.format(identificador=servicio.identificador)
    reglas = _reglas(ip, usuario, clave, abrir, comentario)
    if not reglas:
        return f"no había un corte de tráfico simulado en {servicio.nombre}"
    for identificador_regla in reglas:
        _llamar(
            ip,
            "/rest/ip/firewall/filter/remove",
            usuario,
            clave,
            abrir,
            "POST",
            {"numbers": identificador_regla},
        )
    return f"tráfico de {servicio.nombre} restaurado"


def _reglas(ip: str, usuario: str, clave: str, abrir, comentario: str) -> list[str]:
    crudo = _llamar(ip, "/rest/ip/firewall/filter", usuario, clave, abrir)
    try:
        datos = json.loads(crudo) if crudo else []
    except json.JSONDecodeError as exc:
        raise ControlError(f"{ip}: la lista de filtro no se pudo leer") from exc
    if isinstance(datos, dict):
        datos = [datos]
    return [
        str(fila[".id"])
        for fila in datos
        if isinstance(fila, dict) and fila.get("comment") == comentario and fila.get(".id")
    ]


def ping_destino(
    ip: str,
    destino: str,
    usuario: str,
    clave: str,
    abrir=urllib.request.urlopen,
    origen: str | None = None,
) -> bool | None:
    from servicios import ping_contesta

    cuerpo_ping = {"address": destino, "count": "1"}
    if origen:
        cuerpo_ping["src-address"] = origen
    try:
        cuerpo = _llamar(
            ip,
            "/rest/ping",
            usuario,
            clave,
            abrir,
            "POST",
            cuerpo_ping,
        )
    except ControlError:
        return None
    return ping_contesta(cuerpo)


def main(argv: list[str] | None = None) -> int:
    import os
    import sys
    from pathlib import Path

    from inventory import cargar_inventario

    argumentos = list(sys.argv[1:] if argv is None else argv)
    uso = "Uso: snmp-off|snmp-on NODO | cortar|restaurar a|b"
    if len(argumentos) != 2:
        print(uso, file=sys.stderr)
        return 2
    accion, objetivo = argumentos
    raiz = Path(__file__).resolve().parent.parent
    ruta_entorno = os.environ.get("NMS_TOPOLOGIA") or ""
    ruta = ruta_entorno if ruta_entorno and Path(ruta_entorno).is_file() else str(raiz / "mpls-nos.clab.yml")
    inventario = cargar_inventario(ruta)
    usuario = os.environ.get("ROS_USUARIO", "admin")
    clave = os.environ.get("ROS_CLAVE", "admin")
    try:
        if accion == "snmp-off":
            print(fijar_snmp(inventario, objetivo, False, usuario, clave))
        elif accion == "snmp-on":
            print(fijar_snmp(inventario, objetivo, True, usuario, clave))
        elif accion == "cortar":
            print(cortar_trafico(inventario, objetivo, usuario, clave))
        elif accion == "restaurar":
            print(restaurar_trafico(inventario, objetivo, usuario, clave))
        else:
            print(uso, file=sys.stderr)
            return 2
    except ControlError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

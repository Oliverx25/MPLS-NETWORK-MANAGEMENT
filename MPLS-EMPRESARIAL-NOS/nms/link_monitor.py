"""Estados de interfaz y de enlace a partir del último sondeo.

El estado del enlace es el de los puertos declarados en la topología.
No es el estado de la VPN. Un agente que no responde deja el nodo en
UNREACHABLE y no convierte sus interfaces en DOWN.
"""

from __future__ import annotations

from dataclasses import dataclass

from inventory import Enlace, Inventario, Nodo
from snmp_manager import MuestraNodo

ESTADOS = ("UP", "DOWN", "ADMIN_DOWN", "DEGRADED", "UNKNOWN", "UNREACHABLE", "SIN_AGENTE")
FALLAS_ENLACE = {"DOWN", "ADMIN_DOWN", "DEGRADED"}

# Mayor número gana al correlacionar dos extremos con agente.
_PRIORIDAD = {
    "ADMIN_DOWN": 50,
    "DOWN": 40,
    "DEGRADED": 30,
    "UNREACHABLE": 20,
    "UNKNOWN": 10,
    "UP": 0,
    "SIN_AGENTE": -1,
}


def interfaz_excluida(nombre: str) -> bool:
    """Loopback y ether1 de gestión no abren incidentes."""
    base = nombre.strip().lower().split("/")[-1]
    return base in {"ether1", "lo", "loopback"} or base.startswith("loopback")


def clasificar_interfaz(admin: int | None, oper: int | None, nodo_inalcanzable: bool = False) -> str:
    if nodo_inalcanzable:
        return "UNREACHABLE"
    if admin == 2:
        return "ADMIN_DOWN"
    if admin == 3:
        return "DEGRADED"
    if oper == 1:
        return "UP"
    if oper == 2:
        return "DOWN"
    if oper in {3, 5, 7}:
        return "DEGRADED"
    return "UNKNOWN"


def correlacionar_enlace(
    estado_a: str,
    estado_b: str,
    snmp_a: bool,
    snmp_b: bool,
) -> tuple[str, str]:
    """Devuelve (estado del enlace, alcance).

    Con un solo extremo SNMP se usa ese extremo y el alcance queda en
    ``un_extremo``. El otro lado no recibe un estado inventado.
    """
    if snmp_a and not snmp_b:
        return estado_a, "un_extremo"
    if snmp_b and not snmp_a:
        return estado_b, "un_extremo"
    if not snmp_a and not snmp_b:
        return "UNKNOWN", "sin_snmp"
    relevantes = [estado for estado in (estado_a, estado_b) if estado != "SIN_AGENTE"]
    if not relevantes:
        return "UNKNOWN", "ambos_extremos"
    peor = max(relevantes, key=lambda estado: _PRIORIDAD.get(estado, 0))
    return peor, "ambos_extremos"


@dataclass
class ExtremoObservado:
    nodo: str
    interfaz: str
    estado: str
    tiene_snmp: bool


@dataclass
class EnlaceObservado:
    identificador: str
    extremo_a: ExtremoObservado
    extremo_b: ExtremoObservado
    estado: str
    alcance: str
    vigilado: bool
    ultimo_cambio: str | None = None


def _buscar(muestra: MuestraNodo, interfaz: str):
    if interfaz in muestra.interfaces:
        return muestra.interfaces[interfaz]
    for nombre, iface in muestra.interfaces.items():
        if nombre.lower() == interfaz.lower():
            return iface
    return None


def _estado_extremo(nodo: Nodo, interfaz: str, muestras: dict[str, MuestraNodo]) -> str:
    if not nodo.admite_snmp:
        return "SIN_AGENTE"
    muestra = muestras.get(nodo.nombre)
    if muestra is None:
        return "UNKNOWN"
    if not muestra.alcanzable:
        return "UNREACHABLE"
    iface = _buscar(muestra, interfaz)
    if iface is None:
        return "UNKNOWN"
    return clasificar_interfaz(iface.admin, iface.oper, False)


def enlace_vigilado(enlace: Enlace, nodos: dict[str, Nodo]) -> bool:
    for extremo in (enlace.extremo_a, enlace.extremo_b):
        nodo = nodos.get(extremo.nodo)
        if nodo and nodo.admite_snmp and not interfaz_excluida(extremo.interfaz):
            return True
    return False


def evaluar(inventario: Inventario, muestras: dict[str, MuestraNodo]) -> list[EnlaceObservado]:
    resultado: list[EnlaceObservado] = []
    for enlace in inventario.enlaces:
        nodo_a = inventario.nodos[enlace.extremo_a.nodo]
        nodo_b = inventario.nodos[enlace.extremo_b.nodo]
        estado_a = _estado_extremo(nodo_a, enlace.extremo_a.interfaz, muestras)
        estado_b = _estado_extremo(nodo_b, enlace.extremo_b.interfaz, muestras)
        estado, alcance = correlacionar_enlace(estado_a, estado_b, nodo_a.admite_snmp, nodo_b.admite_snmp)
        resultado.append(
            EnlaceObservado(
                identificador=enlace.identificador,
                extremo_a=ExtremoObservado(
                    enlace.extremo_a.nodo, enlace.extremo_a.interfaz, estado_a, nodo_a.admite_snmp
                ),
                extremo_b=ExtremoObservado(
                    enlace.extremo_b.nodo, enlace.extremo_b.interfaz, estado_b, nodo_b.admite_snmp
                ),
                estado=estado,
                alcance=alcance,
                vigilado=enlace_vigilado(enlace, inventario.nodos),
            )
        )
    return resultado

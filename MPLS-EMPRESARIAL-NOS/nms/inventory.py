"""Inventario leído de mpls-nos.clab.yml.

El YAML es la única fuente de nodos, enlaces, interfaces e IP de gestión.
``topology-data.json`` solo distingue declarado de desplegado; sus enlaces
no se copian. Rol, empresa y sede salen de una tabla por nombre de nodo
porque las etiquetas de Containerlab no traen la empresa.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Ficha:
    rol: str
    empresa: str | None
    sede: str | None
    snmp: bool


# Tabla pequeña. Un nodo que mañana aparezca en el YAML se parsea igual;
# si no está aquí queda como desconocido y, si es CHR, con SNMP.
CATALOGO: dict[str, Ficha] = {
    "pe1": Ficha("PE", "ISP", None, True),
    "pe2": Ficha("PE", "ISP", None, True),
    "p": Ficha("P", "ISP", None, True),
    "p2": Ficha("P", "ISP", None, True),
    "ce1": Ficha("CE", "A", "sucursal", True),
    "ce2": Ficha("CE", "A", "centro de datos", True),
    "ce-b1": Ficha("CE", "B", "sucursal", True),
    "ce-b2": Ficha("CE", "B", "centro de datos", True),
    "pc-a": Ficha("cliente", "A", "sucursal", False),
    "srv-a": Ficha("cliente", "A", "centro de datos", False),
    "pc-b": Ficha("cliente", "B", "sucursal", False),
    "srv-b": Ficha("cliente", "B", "centro de datos", False),
    "inet": Ficha("externo", None, None, False),
}


@dataclass(frozen=True)
class Extremo:
    nodo: str
    interfaz: str


@dataclass(frozen=True)
class Nodo:
    nombre: str
    kind: str
    imagen: str | None
    direccion_gestion: str | None
    rol: str
    empresa: str | None
    sede: str | None
    admite_snmp: bool
    desplegado: bool | None


@dataclass(frozen=True)
class Enlace:
    identificador: str
    extremo_a: Extremo
    extremo_b: Extremo


@dataclass(frozen=True)
class Inventario:
    nombre: str
    nodos: dict[str, Nodo]
    enlaces: list[Enlace]
    solo_desplegados: tuple[str, ...]

    def nodos_snmp(self) -> list[Nodo]:
        return [nodo for nodo in self.nodos.values() if nodo.admite_snmp]

    def interfaces_de(self, nombre: str) -> list[str]:
        encontradas: list[str] = []
        for enlace in self.enlaces:
            for extremo in (enlace.extremo_a, enlace.extremo_b):
                if extremo.nodo == nombre and extremo.interfaz not in encontradas:
                    encontradas.append(extremo.interfaz)
        return encontradas


def identificador_enlace(extremo_a: Extremo, extremo_b: Extremo) -> str:
    par = sorted(((extremo_a.nodo, extremo_a.interfaz), (extremo_b.nodo, extremo_b.interfaz)))
    return f"{par[0][0]}:{par[0][1]}--{par[1][0]}:{par[1][1]}"


def _partir_extremo(valor: object) -> Extremo:
    """Acepta ``nodo:interfaz`` o el mapa ``node``/``interface`` de Containerlab.

    El YAML vivo usa el mapa cuando el enlace fija la MAC (``type: veth``).
    """
    if isinstance(valor, dict):
        nodo = str(valor.get("node") or "").strip()
        interfaz = str(valor.get("interface") or "").strip()
        if not nodo or not interfaz:
            raise ValueError(f"Extremo incompleto: {valor}")
        return Extremo(nodo, interfaz)
    texto = str(valor)
    if ":" not in texto:
        raise ValueError(f"Extremo sin interfaz: {texto}")
    nodo, interfaz = texto.split(":", 1)
    nodo = nodo.strip()
    interfaz = interfaz.strip()
    if not nodo or not interfaz:
        raise ValueError(f"Extremo incompleto: {texto}")
    return Extremo(nodo, interfaz)


def _direccion(valor: object) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    return texto.split("/", 1)[0]


def _admite_snmp(nombre: str, kind: str, ficha: Ficha | None) -> bool:
    if ficha is not None:
        return ficha.snmp
    if kind == "mikrotik_chr":
        return True
    return False


def _nombres_desplegados(ruta: Path | None) -> set[str] | None:
    if ruta is None:
        return None
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    nodos = datos.get("nodes") or {}
    if isinstance(nodos, dict):
        return set(nodos)
    if isinstance(nodos, list):
        return {str(item.get("name") or item.get("id")) for item in nodos if isinstance(item, dict)}
    return set()


def cargar_inventario(ruta_topologia: Path | str, ruta_despliegue: Path | str | None = None) -> Inventario:
    ruta = Path(ruta_topologia)
    documento = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    topologia = documento.get("topology") or {}
    kinds = topologia.get("kinds") or {}
    crudos = topologia.get("nodes") or {}
    if not isinstance(crudos, dict):
        raise ValueError("topology.nodes no es un mapa")

    despliegue = _nombres_desplegados(Path(ruta_despliegue) if ruta_despliegue else None)
    nodos: dict[str, Nodo] = {}
    for nombre, spec in crudos.items():
        spec = spec or {}
        kind = str(spec.get("kind") or "")
        imagen = spec.get("image")
        if not imagen and kind in kinds:
            imagen = (kinds.get(kind) or {}).get("image")
        ficha = CATALOGO.get(str(nombre))
        if despliegue is None:
            desplegado = None
        else:
            desplegado = str(nombre) in despliegue
        nodos[str(nombre)] = Nodo(
            nombre=str(nombre),
            kind=kind,
            imagen=str(imagen) if imagen else None,
            direccion_gestion=_direccion(spec.get("mgmt-ipv4")),
            rol=ficha.rol if ficha else "desconocido",
            empresa=ficha.empresa if ficha else None,
            sede=ficha.sede if ficha else None,
            admite_snmp=_admite_snmp(str(nombre), kind, ficha),
            desplegado=desplegado,
        )

    enlaces: list[Enlace] = []
    for crudo in topologia.get("links") or []:
        extremos = (crudo or {}).get("endpoints")
        if not isinstance(extremos, (list, tuple)) or len(extremos) != 2:
            raise ValueError(f"Enlace con extremos inesperados: {crudo!r}")
        extremo_a = _partir_extremo(extremos[0])
        extremo_b = _partir_extremo(extremos[1])
        for extremo in (extremo_a, extremo_b):
            if extremo.nodo not in nodos:
                raise ValueError(f"El enlace menciona el nodo desconocido {extremo.nodo}")
        enlaces.append(
            Enlace(
                identificador=identificador_enlace(extremo_a, extremo_b),
                extremo_a=extremo_a,
                extremo_b=extremo_b,
            )
        )

    solo = tuple(sorted(despliegue - set(nodos))) if despliegue is not None else ()
    return Inventario(
        nombre=str(documento.get("name") or ruta.stem),
        nodos=nodos,
        enlaces=enlaces,
        solo_desplegados=solo,
    )

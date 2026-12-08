"""Posiciones fijas a partir de las anotaciones de TopoViewer.

dash-cytoscape 1.0.2 embebe cytoscape.js 3. Su layout ``preset`` asigna
``position()`` absoluta y se salta los padres; ``relativePosition()`` sí
sumaría el centro del grupo. Con esta versión los hijos conservan la
coordenada de la anotación. ``coordenada_relativa`` resta el centro del
grupo para el caso en que el motor trate la posición del hijo como relativa.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from inventory import Inventario

# Ver el comentario del módulo. No reorganizar: el layout no se vuelve a pedir.
USA_POSICION_RELATIVA = False

COLOR = {
    "UP": "#3ddc97",
    "DOWN": "#ff5c5c",
    "ADMIN_DOWN": "#f08a3a",
    "DEGRADED": "#f5c451",
    "UNKNOWN": "#8b97a8",
    "UNREACHABLE": "#8b97a8",
    "SIN_AGENTE": "#6e7b8b",
}
FORMA = {
    "UP": "ellipse",
    "DOWN": "diamond",
    "ADMIN_DOWN": "rectangle",
    "DEGRADED": "triangle",
    "UNKNOWN": "hexagon",
    "UNREACHABLE": "octagon",
}
LINEA = {
    "UP": "solid",
    "DOWN": "dashed",
    "ADMIN_DOWN": "dashed",
    "DEGRADED": "dotted",
    "UNKNOWN": "dotted",
    "UNREACHABLE": "dotted",
}
MARCA = {
    "UP": "operativo",
    "DOWN": "caído",
    "ADMIN_DOWN": "admin",
    "DEGRADED": "degradado",
    "UNKNOWN": "desconocido",
    "UNREACHABLE": "inalcanzable",
    "SIN_AGENTE": "sin agente",
}
ANCHO = {
    "UP": 2,
    "DOWN": 3,
    "ADMIN_DOWN": 4,
    "DEGRADED": 3,
    "UNKNOWN": 1.5,
    "UNREACHABLE": 2,
}


@dataclass(frozen=True)
class Caja:
    identificador: str
    nombre: str
    x: float
    y: float
    ancho: float
    alto: float
    borde: str
    etiqueta: str


@dataclass(frozen=True)
class Punto:
    x: float
    y: float
    grupo: str | None


@dataclass(frozen=True)
class Anotaciones:
    nodos: dict[str, Punto]
    grupos: dict[str, Caja]


def cargar_anotaciones(ruta: Path | str | None) -> Anotaciones:
    if ruta is None or not Path(ruta).is_file():
        return Anotaciones({}, {})
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    grupos = {}
    for grupo in datos.get("groupStyleAnnotations") or []:
        posicion = grupo.get("position") or {}
        grupos[grupo["id"]] = Caja(
            identificador=grupo["id"],
            nombre=str(grupo.get("name") or grupo["id"]),
            x=float(posicion.get("x", 0)),
            y=float(posicion.get("y", 0)),
            ancho=float(grupo.get("width") or 0),
            alto=float(grupo.get("height") or 0),
            borde=str(grupo.get("borderColor") or "#3d4a5c"),
            etiqueta=str(grupo.get("labelColor") or "#c5d0dc"),
        )
    nodos = {}
    for nodo in datos.get("nodeAnnotations") or []:
        posicion = nodo.get("position") or {}
        nodos[nodo["id"]] = Punto(
            x=float(posicion.get("x", 0)),
            y=float(posicion.get("y", 0)),
            grupo=nodo.get("groupId"),
        )
    return Anotaciones(nodos, grupos)


def centro_grupo(caja: Caja) -> tuple[float, float]:
    if caja.ancho and caja.alto:
        return caja.x + caja.ancho / 2, caja.y + caja.alto / 2
    return caja.x, caja.y


def coordenada_relativa(x: float, y: float, caja: Caja) -> tuple[float, float]:
    cx, cy = centro_grupo(caja)
    return x - cx, y - cy


def _posicion(nombre: str, anotaciones: Anotaciones, reserva: tuple[float, float]) -> tuple[float, float, str | None]:
    punto = anotaciones.nodos.get(nombre)
    if punto is None:
        return reserva[0], reserva[1], None
    if punto.grupo and USA_POSICION_RELATIVA and punto.grupo in anotaciones.grupos:
        relativo = coordenada_relativa(punto.x, punto.y, anotaciones.grupos[punto.grupo])
        return relativo[0], relativo[1], punto.grupo
    return punto.x, punto.y, punto.grupo


def construir_elementos(inventario: Inventario, anotaciones: Anotaciones) -> tuple[list[dict], str]:
    grupos_usados: dict[str, Caja] = {}
    posiciones: dict[str, tuple[float, float, str | None]] = {}
    huerfanos = 0
    for nombre in inventario.nodos:
        punto = anotaciones.nodos.get(nombre)
        if punto is None:
            reserva = (80.0, 780.0 + huerfanos * 70)
            huerfanos += 1
        else:
            reserva = (punto.x, punto.y)
        x, y, grupo = _posicion(nombre, anotaciones, reserva)
        posiciones[nombre] = (x, y, grupo)
        if grupo and grupo in anotaciones.grupos:
            grupos_usados[grupo] = anotaciones.grupos[grupo]
        elif grupo:
            grupos_usados.setdefault(
                grupo,
                Caja(grupo, grupo, 0, 0, 0, 0, "#3d4a5c", "#c5d0dc"),
            )

    elementos: list[dict] = []
    for grupo in grupos_usados.values():
        cx, cy = centro_grupo(grupo)
        elementos.append(
            {
                "data": {
                    "id": grupo.identificador,
                    "label": grupo.nombre,
                    "rol": "grupo",
                },
                "position": {"x": cx, "y": cy},
                "classes": "grupo",
                "selectable": True,
            }
        )
    for nombre, nodo in inventario.nodos.items():
        x, y, grupo = posiciones[nombre]
        datos = {
            "id": nombre,
            "label": _etiqueta_nodo(nodo),
            "rol": nodo.rol,
            "admite_snmp": "si" if nodo.admite_snmp else "no",
        }
        if grupo:
            datos["parent"] = grupo
        elementos.append(
            {
                "data": datos,
                "position": {"x": x, "y": y},
                "classes": f"rol-{nodo.rol.lower()}",
            }
        )
    for enlace in inventario.enlaces:
        elementos.append(
            {
                "data": {
                    "id": enlace.identificador,
                    "source": enlace.extremo_a.nodo,
                    "target": enlace.extremo_b.nodo,
                    "label": f"{enlace.extremo_a.interfaz} — {enlace.extremo_b.interfaz}",
                    "puerto_a": enlace.extremo_a.interfaz,
                    "puerto_b": enlace.extremo_b.interfaz,
                }
            }
        )
    firma = json.dumps(
        [
            [elemento["data"]["id"], elemento.get("position"), elemento["data"].get("parent")]
            for elemento in elementos
        ],
        sort_keys=True,
    )
    return elementos, firma


def _etiqueta_nodo(nodo) -> str:
    partes = [nodo.nombre, nodo.rol]
    if nodo.empresa:
        partes.append(nodo.empresa)
    if not nodo.admite_snmp:
        partes.append("sin SNMP")
    return "\n".join(partes)


def construir_hoja(inventario: Inventario, anotaciones: Anotaciones, enlaces_por_id: dict, nodos_estado: dict) -> list[dict]:
    hoja: list[dict] = [
        {
            "selector": "node",
            "style": {
                "label": "data(label)",
                "color": "#e8edf4",
                "text-outline-width": 2,
                "text-outline-color": "#0e1218",
                "font-size": 11,
                "text-wrap": "wrap",
                "text-max-width": 96,
                "background-color": "#5c6778",
                "width": 42,
                "height": 42,
            },
        },
        {
            "selector": "node[admite_snmp = 'no']",
            "style": {"shape": "round-rectangle", "background-color": "#5c6778", "width": 54, "height": 36},
        },
        {
            "selector": ":parent",
            "style": {
                "shape": "round-rectangle",
                "background-opacity": 0.08,
                "border-width": 1,
                "padding": 18,
                "text-valign": "top",
                "text-halign": "center",
                "font-size": 12,
                "text-margin-y": -2,
            },
        },
        {
            "selector": "edge",
            "style": {
                "curve-style": "bezier",
                "width": 2,
                "line-color": "#8b97a8",
                "label": "data(label)",
                "font-size": 9,
                "color": "#d5dbe6",
                "text-background-color": "#0e1218",
                "text-background-opacity": 0.9,
                "text-background-padding": 2,
                "text-rotation": "autorotate",
            },
        },
        {
            "selector": ":selected",
            "style": {"border-width": 3, "border-color": "#d6e4ff", "line-color": "#d6e4ff"},
        },
    ]
    for grupo in anotaciones.grupos.values():
        hoja.append(
            {
                "selector": f"node[id = '{grupo.identificador}']",
                "style": {
                    "background-color": grupo.borde,
                    "border-color": grupo.borde,
                    "color": grupo.etiqueta,
                },
            }
        )
    for nombre, nodo in inventario.nodos.items():
        if not nodo.admite_snmp:
            continue
        estado = nodos_estado.get(nombre, "UNKNOWN")
        hoja.append(
            {
                "selector": f"node[id = '{nombre}']",
                "style": {
                    "background-color": COLOR.get(estado, COLOR["UNKNOWN"]),
                    "shape": FORMA.get(estado, "hexagon"),
                    "label": f"{_etiqueta_nodo(nodo)}\n{MARCA.get(estado, estado)}",
                },
            }
        )
    for enlace in inventario.enlaces:
        observado = enlaces_por_id.get(enlace.identificador)
        estado = observado.estado if observado else "UNKNOWN"
        texto = f"{enlace.extremo_a.interfaz} — {enlace.extremo_b.interfaz} · {MARCA.get(estado, estado)}"
        hoja.append(
            {
                "selector": f"edge[id = '{enlace.identificador}']",
                "style": {
                    "line-color": COLOR.get(estado, COLOR["UNKNOWN"]),
                    "line-style": LINEA.get(estado, "dotted"),
                    "width": ANCHO.get(estado, 2),
                    "label": texto,
                },
            }
        )
    return hoja

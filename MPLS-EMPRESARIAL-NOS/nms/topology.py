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
# Anillo por rol. El relleno sigue siendo el estado del nodo.
ANILLO = {
    "PE": "#b7d0ff",
    "P": "#8fe0c8",
    "CE": "#f0d48a",
    "cliente": "#93a4b8",
    "externo": "#d2c4f8",
}
TAMANO = {"PE": 44, "P": 44, "CE": 36}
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
    "UP": 2.8,
    "DOWN": 3.6,
    "ADMIN_DOWN": 4.2,
    "DEGRADED": 3.4,
    "UNKNOWN": 1.8,
    "UNREACHABLE": 2.4,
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
    """Nombre y rol. La empresa ya figura en el recuadro del grupo."""
    if not nodo.admite_snmp:
        return f"{nodo.nombre}\n{nodo.rol}"
    return nodo.nombre


def _etiqueta_con_estado(nodo, estado: str) -> str:
    return f"{nodo.nombre}\n{nodo.rol} · {MARCA.get(estado, estado)}"


def _regla(selector: str, style: dict) -> dict:
    return {"selector": selector, "style": style}


def construir_hoja(inventario: Inventario, anotaciones: Anotaciones, enlaces_por_id: dict, nodos_estado: dict) -> list[dict]:
    """Hoja oscura. El mapa muestra el estado; el puerto aparece al seleccionar el enlace."""
    hoja: list[dict] = [
        _regla(
            "node",
            {
                "label": "data(label)",
                "color": "#f4f7fb",
                "text-outline-width": 3,
                "text-outline-color": "#0e1218",
                "font-size": 11,
                "font-weight": 600,
                "text-wrap": "wrap",
                "text-max-width": 136,
                "text-valign": "bottom",
                "text-halign": "center",
                "text-margin-y": 8,
                "text-events": "no",
                "background-color": "#5c6778",
                "border-width": 2,
                "border-color": "#0b1016",
                "width": 34,
                "height": 34,
                "overlay-opacity": 0,
                "underlay-color": "#5c6778",
                "underlay-opacity": 0.28,
                "underlay-padding": 7,
            },
        ),
        _regla(
            "node[admite_snmp = 'no']",
            {
                "shape": "round-rectangle",
                "background-color": "#3e4c5e",
                "width": 66,
                "height": 30,
                "border-width": 1.5,
                "border-color": ANILLO["cliente"],
                "font-size": 10,
                "underlay-opacity": 0.14,
            },
        ),
        _regla(
            "node.rol-externo",
            {
                "shape": "hexagon",
                "background-color": "#3a3158",
                "border-color": ANILLO["externo"],
                "border-style": "dashed",
                "width": 46,
                "height": 46,
                "color": "#f6f0ff",
            },
        ),
        _regla(
            ":parent",
            {
                "shape": "round-rectangle",
                "background-opacity": 0.2,
                "border-width": 1.5,
                "border-opacity": 0.95,
                "padding": 34,
                "text-valign": "top",
                "text-halign": "center",
                "text-margin-y": 8,
                "text-max-width": 168,
                "font-size": 11,
                "font-weight": 600,
                "text-outline-width": 0,
                "underlay-opacity": 0,
            },
        ),
        _regla(
            "edge",
            {
                "curve-style": "bezier",
                "width": 2.8,
                "line-cap": "round",
                "line-color": "#8b97a8",
                "opacity": 0.96,
                "font-size": 11,
                "font-weight": 600,
                "color": "#d5deea",
                "text-rotation": "autorotate",
                "text-background-color": "#10161e",
                "text-background-opacity": 0.94,
                "text-background-padding": 2,
                "text-events": "no",
                "overlay-opacity": 0,
                "z-index": 1,
            },
        ),
    ]
    for grupo in anotaciones.grupos.values():
        hoja.append(
            _regla(
                f"node[id = '{grupo.identificador}']",
                {
                    "background-color": grupo.borde,
                    "border-color": grupo.borde,
                    "color": grupo.etiqueta,
                },
            )
        )
    for nombre, nodo in inventario.nodos.items():
        if not nodo.admite_snmp:
            continue
        estado = nodos_estado.get(nombre, "UNKNOWN")
        color = COLOR.get(estado, COLOR["UNKNOWN"])
        medida = TAMANO.get(nodo.rol, 36)
        hoja.append(
            _regla(
                f"node[id = '{nombre}']",
                {
                    "background-color": color,
                    "border-color": ANILLO.get(nodo.rol, "#d0d7e2"),
                    "border-width": 2.5,
                    "shape": FORMA.get(estado, "hexagon"),
                    "width": medida,
                    "height": medida,
                    "underlay-color": color,
                    "underlay-shape": FORMA.get(estado, "ellipse"),
                    "label": _etiqueta_con_estado(nodo, estado),
                },
            )
        )
    for enlace in inventario.enlaces:
        observado = enlaces_por_id.get(enlace.identificador)
        estado = observado.estado if observado else "UNKNOWN"
        color = COLOR.get(estado, COLOR["UNKNOWN"])
        estilo = {
            "line-color": color,
            "line-style": LINEA.get(estado, "dotted"),
            "width": ANCHO.get(estado, 2),
        }
        if estado != "UP":
            estilo.update(
                {
                    "label": MARCA.get(estado, estado),
                    "color": color,
                    "font-size": 11,
                    "font-weight": 700,
                    "text-background-color": "#0e1218",
                    "text-background-opacity": 1,
                    "text-background-padding": 3,
                    "z-index": 4,
                }
            )
        hoja.append(_regla(f"edge[id = '{enlace.identificador}']", estilo))
    # Al final, para que ganen al color de rol y al grosor del enlace sano.
    hoja.append(
        _regla(
            "node:selected",
            {
                "border-color": "#f7f9ff",
                "border-width": 3.5,
                "underlay-opacity": 0.55,
                "underlay-padding": 10,
            },
        )
    )
    hoja.append(
        _regla(
            "node.grupo:selected",
            {
                "underlay-opacity": 0,
                "border-width": 2,
                "border-color": "#f7f9ff",
                "background-opacity": 0.3,
            },
        )
    )
    hoja.append(
        _regla(
            "edge:selected",
            {
                "width": 5.5,
                "opacity": 1,
                "z-index": 9,
                "font-size": 11,
                "color": "#f7f9ff",
                "text-background-opacity": 1,
                "source-label": "data(puerto_a)",
                "target-label": "data(puerto_b)",
                "source-text-offset": 46,
                "target-text-offset": 46,
                "source-text-margin-y": -11,
                "target-text-margin-y": -11,
            },
        )
    )
    return hoja

"""Mapa «Núcleo y sedes» para andrewbmchugh-flow-panel 1.20.1 en Grafana 11.6.3.

La geometría sale del TopoViewer: topologia/exportar-topologia.sh exporta
mpls-nos.clab.yml y sus anotaciones como Grafana bundle (la misma exportación
que Export SVG > Grafana bundle) y lo guarda en topologia/mpls-nos.grafana.json.
Este módulo toma ese SVG y lo completa con lo que el panel necesita:

- Nombres visibles (PE1, P1, CE-B1…) en lugar de los de Containerlab, con el
  contenedor, la loopback o el AS y las interfaces RouterOS en el tooltip.
- Las direcciones de las anotaciones de texto, que el exportador deja fuera.
- Un trazo con flechas para el camino de PE1 a PE2, a rayas si es inferido.
- Marcas de estado en los puertos con medición y tasas que se muestran con
  «Mostrar tráfico».

El YAML y el bundle se comparan al construir: si un nodo o enlace no coincide,
hay que volver a exportar.
"""

from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

AQUI = Path(__file__).resolve().parent
LAB = AQUI.parents[1]
TOPOLOGIA = LAB / "mpls-nos.clab.yml"
ANOTACIONES = LAB / "mpls-nos.clab.yml.annotations.json"
BUNDLE = AQUI / "topologia" / "mpls-nos.grafana.json"

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)

# Nombre de Containerlab -> (etiqueta visible, papel). P1 es «p» en Containerlab.
EQUIPOS = {
    "pe1": ("PE1", "PE"),
    "p": ("P1", "P"),
    "p2": ("P2", "P"),
    "pe2": ("PE2", "PE"),
    "ce1": ("CE1", "CE"),
    "ce2": ("CE2", "CE"),
    "ce-b1": ("CE-B1", "CE"),
    "ce-b2": ("CE-B2", "CE"),
    "pc-a": ("PC-A", "PC"),
    "pc-b": ("PC-B", "PC"),
    "srv-a": ("SRV-A", "servidor"),
    "srv-b": ("SRV-B", "servidor"),
}
ROUTERS_NUCLEO = ("pe1", "p", "p2", "pe2")
# Enlace del colector -> extremos en el sentido PE1 → PE2, y extremo con contador.
NUCLEO = {
    "PE1 — P1": ("pe1", "p", ("pe1", "ether3")),
    "P1 — P2": ("p", "p2", ("p", "ether4")),
    "P2 — PE2": ("p2", "pe2", ("p2", "ether3")),
    "PE1 — P2": ("pe1", "p2", ("pe1", "ether4")),
    "P1 — PE2": ("p", "pe2", ("p", "ether3")),
}

TRAFICO = "Mostrar tráfico"
FUENTE = "Inter, Helvetica, Arial, sans-serif"
TEXTO = "#e7edf5"
TEXTO_SUAVE = "#9aa7b5"
FONDO = "#111217"
OK = "#2e9d57"
FALLO = "#e5484d"
SIN_DATOS = "#5b6573"
DISPONIBLE = "#7d8796"
PRINCIPAL = "#3d8bff"
RESPALDO = "#b36bff"
OTRO = "#f5b82e"

UMBRAL_PUERTO = [
    {"color": FALLO, "level": 0},
    {"color": OK, "level": 1},
    {"color": FALLO, "level": 2},
    {"color": SIN_DATOS, "level": 3},
]
UMBRAL_ENLACE = [
    {"color": FALLO, "level": 0},
    {"color": DISPONIBLE, "level": 1},
    {"color": "#3b4350", "level": 3},
]
UMBRAL_CAMINO = [
    {"color": "#3b4350", "level": 0},
    {"color": PRINCIPAL, "level": 3},
    {"color": RESPALDO, "level": 4},
    {"color": OTRO, "level": 5},
    {"color": PRINCIPAL, "level": 6},
    {"color": RESPALDO, "level": 7},
    {"color": OTRO, "level": 8},
]


def q(etiqueta: str) -> str:
    return f"{{{SVG}}}{etiqueta}"


def clases(el: ET.Element) -> set[str]:
    return set(el.get("class", "").split())


def detalle(empresa: str | None = None, **variables: str) -> str:
    # Sin ${__from}: el panel reinterpreta la cadena en cada render. params: all
    # copia la consulta de la portada: from, to, timezone y refresh.
    consulta = ["orgId=1"]
    if empresa is not None:
        consulta.append(f"var-empresa={quote(empresa, safe='$')}")
    for clave, valor in variables.items():
        consulta.append(f"var-{clave}={quote(valor, safe='$')}")
    return "/d/l3vpn-detalle?" + "&".join(consulta)


def url_enlace(enlace: str) -> str:
    return f"/d/l3vpn-enlace?orgId=1&var-enlace={quote(enlace)}"


def vinculo(url: str) -> dict:
    return {"url": url, "params": "all", "sameTab": True}


# --- entradas ------------------------------------------------------------------


def leer_topologia() -> tuple[list[str], list[tuple[tuple[str, str], tuple[str, str]]]]:
    texto = TOPOLOGIA.read_text(encoding="utf-8")
    nodos_bloque = texto.split("\n  nodes:\n", 1)[1].split("\n  links:\n", 1)[0]
    nodos = re.findall(r"^    ([\w-]+):\s*$", nodos_bloque, re.M)
    enlaces = []
    for a, b in re.findall(r'endpoints:\s*\["([^"]+)",\s*"([^"]+)"\]', texto):
        na, ia = a.split(":", 1)
        nb, ib = b.split(":", 1)
        enlaces.append(((na, ia), (nb, ib)))
    return nodos, enlaces


def leer_bundle() -> str:
    panel = json.loads(BUNDLE.read_text(encoding="utf-8"))["panels"][0]
    return panel["options"]["svg"]


# --- geometría -----------------------------------------------------------------


def numero(valor: float) -> str:
    return f"{valor:.1f}".rstrip("0").rstrip(".")


def recorrido(d: str) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = (float(v) for v in re.findall(r"-?[\d.]+", d)[:4])
    return x1, y1, x2, y2


def texto(x, y, contenido, tam=14, color=TEXTO, ancla="start", peso="500", **extra) -> ET.Element:
    el = ET.Element(
        q("text"),
        {
            "x": numero(x),
            "y": numero(y),
            "dy": "0.35em",
            "font-size": str(tam),
            "font-weight": peso,
            "font-family": FUENTE,
            "fill": color,
            "text-anchor": ancla,
            **extra,
        },
    )
    el.text = contenido
    return el


def titulo(el: ET.Element, contenido: str) -> None:
    hijo = ET.Element(q("title"))
    hijo.text = contenido
    el.insert(0, hijo)


def ancho_texto(contenido: str, tam: float) -> float:
    return len(contenido) * tam * 0.6


class Mapa:
    """SVG del bundle, reordenado en capas y completado con las anotaciones."""

    def __init__(self) -> None:
        self.nodos_yaml, self.enlaces_yaml = leer_topologia()
        self.anotaciones = json.loads(ANOTACIONES.read_text(encoding="utf-8"))
        self.raiz = ET.fromstring(leer_bundle())
        self.celdas: dict[str, dict] = {}
        self.iconos: dict[str, tuple[float, float, float, float]] = {}
        self.puertos: dict[str, tuple[float, float, float]] = {}
        self.medias: dict[str, tuple[str, str, str, str, ET.Element]] = {}
        self.grupo_de: dict[str, str] = {
            n["id"]: n["groupId"] for n in self.anotaciones["nodeAnnotations"] if n.get("groupId")
        }
        self.grupos = {g["id"]: g for g in self.anotaciones["groupStyleAnnotations"]}
        self.textos = {
            t["id"][len("addr-") :]: t["text"]
            for t in self.anotaciones["freeTextAnnotations"]
            if t["id"].startswith("addr-")
        }
        self.vecinos: dict[str, list[tuple[str, str, str]]] = {}
        for (na, ia), (nb, ib) in self.enlaces_yaml:
            self.vecinos.setdefault(na, []).append((ia, nb, ib))
            self.vecinos.setdefault(nb, []).append((ib, na, ia))

    # -- sedes ---------------------------------------------------------------

    def sede(self, grupo: str) -> tuple[str, str]:
        """Empresa y valor de la variable vrf, leídos del nombre del grupo."""
        nombre = self.grupos[grupo]["name"]
        empresa = re.search(r"Empresa (\w)", nombre).group(1)
        vrf = re.search(r"VRF (\S+)", nombre).group(1)
        return empresa, f"{vrf} · empresa {empresa}"

    def url_sede(self, grupo: str) -> str:
        empresa, vrf = self.sede(grupo)
        return detalle(empresa=empresa, protocolo="eBGP", router="$__all", vrf=vrf)

    def url_nodo(self, nodo: str) -> str:
        if nodo in ROUTERS_NUCLEO:
            return detalle(protocolo="$__all", router=EQUIPOS[nodo][0], vrf="$__all")
        return self.url_sede(self.grupo_de[nodo])

    # -- comprobación --------------------------------------------------------

    def comprobar(self, nodos_svg: list[str], medias: list[str]) -> None:
        if sorted(nodos_svg) != sorted(self.nodos_yaml) or set(self.nodos_yaml) != set(EQUIPOS):
            raise SystemExit(f"nodos del bundle {sorted(nodos_svg)} != YAML {sorted(self.nodos_yaml)}")
        esperadas = set()
        for (na, ia), (nb, ib) in self.enlaces_yaml:
            esperadas.add(f"link_id:{na}:{ia}:{nb}:{ib}")
            esperadas.add(f"link_id:{nb}:{ib}:{na}:{ia}")
        if set(medias) != esperadas or len(medias) != 2 * len(self.enlaces_yaml):
            raise SystemExit(
                "los enlaces del bundle no coinciden con el YAML; vuelve a ejecutar "
                "topologia/exportar-topologia.sh"
            )
        for enlace, (a, b, _medido) in NUCLEO.items():
            if not any({na, nb} == {a, b} for (na, _), (nb, _) in self.enlaces_yaml):
                raise SystemExit(f"{enlace}: {a}–{b} no está en el YAML")

    # -- construcción --------------------------------------------------------

    def construir(self) -> str:
        raiz = self.raiz
        capas = {next(iter(clases(el))): el for el in raiz if el.tag == q("g")}
        transformadas = {el.get("transform") for el in capas.values()}
        if len(transformadas) != 1:
            raise SystemExit(f"capas con escalas distintas: {transformadas}")
        grafo = capas["export-graph-layer"]
        aristas = [el for el in grafo if "export-edge" in clases(el)]
        nodos = [el for el in grafo if "export-node" in clases(el)]
        for el in nodos:
            icono = el.find(f".//{q('svg')}")
            self.iconos[el.get("data-id")] = tuple(
                float(icono.get(k)) for k in ("x", "y", "width", "height")
            )
        medias, burbujas = [], []
        for arista in aristas:
            for hijo in arista:
                if "grafana-traffic-half" in clases(hijo):
                    medias.append(hijo)
                elif "edge-label" in clases(hijo):
                    burbujas.append(hijo)
        self.comprobar(list(self.iconos), [m.get("data-cell-id") for m in medias])
        for burbuja in burbujas:
            circulo = burbuja.find(q("circle"))
            self.puertos[circulo.get("data-cell-id")] = (
                float(circulo.get("cx")),
                float(circulo.get("cy")),
                float(circulo.get("r")),
            )

        centro = self.centro_nucleo()
        defs = self.definiciones()
        capa_sedes = self.sedes(capas["annotation-groups-layer"])
        capa_enlaces = ET.Element(q("g"), {"class": "mapa-enlaces"})
        capa_tasas = ET.Element(q("g"), {"class": "mapa-tasas"})
        for media in medias:
            capa_enlaces.append(self.media(media, capa_tasas, centro))
        capa_camino = self.camino()
        capa_nodos = ET.Element(q("g"), {"class": "mapa-nodos"})
        for el in nodos:
            capa_nodos.append(self.nodo(el, centro))
        capa_puertos = ET.Element(q("g"), {"class": "mapa-puertos"})
        for burbuja in burbujas:
            capa_puertos.append(self.puerto(burbuja))

        for hijo in list(raiz):
            raiz.remove(hijo)
        for capa in (defs, capa_sedes, capa_enlaces, capa_camino, capa_nodos, capa_puertos, capa_tasas):
            raiz.append(capa)
        x0, y0, x1, y1 = self.limites()
        raiz.append(self.leyenda(x0, x1, y1 + 30))
        y1 += 30 + 2 * 22
        margen = 6
        raiz.set(
            "viewBox",
            f"{numero(x0 - margen)} {numero(y0 - margen)} "
            f"{numero(x1 - x0 + 2 * margen)} {numero(y1 - y0 + 2 * margen)}",
        )
        raiz.set("preserveAspectRatio", "xMidYMid meet")
        svg = ET.tostring(raiz, encoding="unicode")
        if "dominant-baseline" in svg or "foreignObject" in svg:
            raise SystemExit("el SVG conserva atributos que el panel descarta")
        return svg

    def centro_nucleo(self) -> tuple[float, float]:
        xs = [self.iconos[n][0] + self.iconos[n][2] / 2 for n in ROUTERS_NUCLEO]
        ys = [self.iconos[n][1] + self.iconos[n][3] / 2 for n in ROUTERS_NUCLEO]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    def limites(self) -> tuple[float, float, float, float]:
        xs, ys = [], []
        for grupo in self.grupos.values():
            x, y = grupo["position"]["x"], grupo["position"]["y"]
            xs += [x, x + grupo["width"]]
            ys += [y - 22, y + grupo["height"]]
        # Las etiquetas de los equipos de una sede quedan dentro de su grupo;
        # las del núcleo pueden ir a un lado o encima del icono.
        for nodo in ROUTERS_NUCLEO:
            x, y, w, h = self.iconos[nodo]
            xs += [x - 70, x + w + 70]
            ys += [y - 45, y + h + 45]
        return min(xs), min(ys), max(xs), max(ys)

    def definiciones(self) -> ET.Element:
        defs = ET.Element(q("defs"))
        marca = ET.SubElement(
            defs,
            q("marker"),
            {
                "id": "flecha-camino",
                "viewBox": "0 0 12 12",
                "refX": "6",
                "refY": "6",
                "markerWidth": "18",
                "markerHeight": "18",
                "markerUnits": "userSpaceOnUse",
                "orient": "auto",
            },
        )
        ET.SubElement(
            marca,
            q("path"),
            {"d": "M1.5,1.5 L11,6 L1.5,10.5 Z", "fill": "#f2f6fb", "stroke": FONDO, "stroke-width": "1.2"},
        )
        return defs

    # -- capas ---------------------------------------------------------------

    def sedes(self, capa: ET.Element) -> ET.Element:
        capa.attrib.pop("transform", None)
        capa.set("class", "mapa-sedes")
        for grupo in capa:
            ident = grupo.get("data-id")
            datos = self.grupos[ident]
            celda = f"sede:{ident}"
            grupo.set("id", f"cell-{celda}")
            rect = grupo.find(q("rect"))
            rect.set("fill", datos["borderColor"])
            rect.set("fill-opacity", "0.06")
            rect.set("stroke-width", "1.5")
            rect.set("stroke-opacity", "0.85")
            rotulo = grupo.find(q("text"))
            rotulo.set("font-size", "16")
            rotulo.set("font-weight", "600")
            rotulo.set("font-family", FUENTE)
            rotulo.set("x", numero(datos["position"]["x"] + 4))
            rotulo.set("y", numero(datos["position"]["y"] - 9))
            equipos = " y ".join(
                EQUIPOS[n][0] for n, g in self.grupo_de.items() if g == ident
            )
            titulo(grupo, f"{datos['name']}\n{equipos}\nClic: servicio y VRF de la sede")
            self.celdas[celda] = {"link": vinculo(self.url_sede(ident))}
        return capa

    def media(self, media: ET.Element, capa_tasas: ET.Element, centro) -> ET.Element:
        celda = media.get("data-cell-id")
        _, na, ia, nb, ib = celda.split(":")
        for etiqueta in media.findall(q("text")):
            media.remove(etiqueta)
        trazo = media.find(q("path"))
        trazo.attrib.pop("opacity", None)
        enlace = self.enlace_nucleo(na, nb)
        visibles = f"{EQUIPOS[na][0]} {ia} ↔ {EQUIPOS[nb][0]} {ib}"
        if enlace is None:
            # Acceso: sin contador. Color de la empresa, sin tasa.
            grupo = self.grupo_de.get(na) or self.grupo_de.get(nb)
            trazo.set("stroke", self.grupos[grupo]["borderColor"])
            trazo.set("stroke-width", "4")
            titulo(media, f"Acceso {visibles}\nSin contador de tráfico\nClic: servicio y VRF de la sede")
            self.celdas[celda] = {"link": vinculo(self.url_sede(grupo))}
            return media
        trazo.set("stroke", SIN_DATOS)
        trazo.set("stroke-width", "5")
        trazo.set("stroke-dasharray", "none")
        _a, _b, (nodo_medido, iface_medida) = NUCLEO[enlace]
        medido = f"{EQUIPOS[nodo_medido][0]} {iface_medida}"
        titulo(
            media,
            f"{enlace} · {visibles}\nContador en {medido}\n"
            "Clic: interfaces, estado e histórico RX/TX",
        )
        self.celdas[celda] = {
            "dataRef": f"estado:{enlace}",
            "strokeColor": {"thresholds": UMBRAL_ENLACE},
            "bespoke": {
                "formulas": [
                    f"e = data['estado:{enlace}']",
                    "n = equalText(typeOf(e), 'number') ? e : 3",
                ],
                "drives": [
                    {"elementName": "path", "attribsSet": {"stroke-dasharray": "n == 3 ? '3 7' : 'none'"}}
                ],
            },
            "link": vinculo(url_enlace(enlace)),
        }
        self.medias[celda] = (enlace, na, ia, nb, trazo)
        capa_tasas.append(self.tasa(enlace, na, nb, nodo_medido, trazo, centro))
        return media

    def enlace_nucleo(self, a: str, b: str) -> str | None:
        for enlace, (x, y, _medido) in NUCLEO.items():
            if {a, b} == {x, y}:
                return enlace
        return None

    def tasa(self, enlace, origen, destino, nodo_medido, trazo, centro) -> ET.Element:
        """Etiqueta de la mitad que sale de `origen`: tx si mide ese extremo, rx si no."""
        x1, y1, x2, y2 = recorrido(trazo.get("d"))
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        dx, dy = x2 - x1, y2 - y1
        largo = math.hypot(dx, dy) or 1
        nx, ny = -dy / largo, dx / largo
        if nx * (mx - centro[0]) + ny * (my - centro[1]) < 0:
            nx, ny = -nx, -ny
        if abs(nx) < 1e-6:
            nx = 1.0
        ancla = "start" if nx > 0 else "end"
        sentido = "tx" if origen == nodo_medido else "rx"
        celda = f"tasa:{enlace}:{sentido}"
        el = texto(
            mx + nx * 12,
            my + ny * 12,
            " ",
            tam=15,
            peso="650",
            ancla=ancla,
            id=f"cell-{celda}",
            stroke=FONDO,
            **{"stroke-width": "4", "paint-order": "stroke", "stroke-linejoin": "round", "visibility": "hidden"},
        )
        flecha = f"{EQUIPOS[origen][0]}→{EQUIPOS[destino][0]}"
        ref = f"tasa:{enlace}:{sentido}"
        medicion = f"medicion:{enlace}"
        # string/concat son de mathjs; format con objeto no entra en el parse del panel.
        self.celdas[celda] = {
            "dataRef": ref,
            "tags": [TRAFICO],
            "label": {"separator": "replace", "bespokeDataRef": "t"},
            "bespoke": {
                "dataRefs": [ref, medicion],
                "formulas": [
                    f"v = data['{ref}']",
                    f"m = data['{medicion}']",
                    "ok = equalText(typeOf(v), 'number')",
                    "n = ok ? v : 0",
                    "bits = concat(string(round(n)), ' bit/s')",
                    "kbits = concat(string(round(n / 100) / 10), ' kbit/s')",
                    "mbits = concat(string(round(n / 10000) / 100), ' Mbit/s')",
                    "u = n < 1000 ? bits : (n < 1000000 ? kbits : mbits)",
                    "sm = equalText(typeOf(m), 'number') ? (m == 0 ? 'sin medición' : 'sin datos') : 'sin datos'",
                    f"t = concat('{flecha} ', ok ? u : sm)",
                ],
                "drives": [
                    {
                        "elementName": "text",
                        "attribsSet": {
                            "visibility": f"equalText(utils.highlighterSelection, '{TRAFICO}') ? 'visible' : 'hidden'"
                        },
                    }
                ],
            },
            "link": vinculo(url_enlace(enlace)),
        }
        return el

    def camino(self) -> ET.Element:
        """Un trazo por enlace del núcleo, de PE1 hacia PE2, oculto si no está en el camino."""
        capa = ET.Element(q("g"), {"class": "mapa-camino"})
        for enlace, (desde, hacia, _medido) in NUCLEO.items():
            extremos = {}
            for celda, (nombre, na, _ia, _nb, trazo) in self.medias.items():
                if nombre != enlace:
                    continue
                x1, y1, x2, y2 = recorrido(trazo.get("d"))
                extremos[na] = (x1, y1)
            (ax, ay), (bx, by) = extremos[desde], extremos[hacia]
            puntos = [(ax + (bx - ax) * f, ay + (by - ay) * f) for f in (0, 0.3, 0.55, 0.8, 1)]
            d = "M " + " L ".join(f"{numero(x)} {numero(y)}" for x, y in puntos)
            celda = f"camino:{enlace}"
            el = ET.SubElement(
                capa,
                q("path"),
                {
                    "id": f"cell-{celda}",
                    "d": d,
                    "fill": "none",
                    "stroke": PRINCIPAL,
                    "stroke-width": "7",
                    "stroke-linecap": "round",
                    "stroke-dasharray": "none",
                    "marker-mid": "url(#flecha-camino)",
                    "visibility": "hidden",
                },
            )
            titulo(
                el,
                f"{enlace}: en el camino de PE1 a PE2\nContinuo: salto instalado en PE1. "
                "A rayas: tramo inferido\nClic: interfaces, estado e histórico RX/TX",
            )
            self.celdas[celda] = {
                "dataRef": f"papel:{enlace}",
                "strokeColor": {"thresholds": UMBRAL_CAMINO},
                "bespoke": {
                    "formulas": [
                        f"v = data['papel:{enlace}']",
                        "n = equalText(typeOf(v), 'number') ? v : 0",
                    ],
                    "drives": [
                        {
                            "elementName": "path",
                            "attribsSet": {
                                "visibility": "n >= 3 ? 'visible' : 'hidden'",
                                "stroke-dasharray": "n >= 6 ? '14 10' : 'none'",
                            },
                        }
                    ],
                },
                "link": vinculo(url_enlace(enlace)),
            }
        return capa

    def lado(self, nodo: str, centro) -> str:
        x, y, w, h = self.iconos[nodo]

        def ocupado(miembro: str, signo: int) -> bool:
            mx, my, mw, mh = self.iconos[miembro]
            for celda, (px, py, _r) in self.puertos.items():
                if celda.split(":")[0] != miembro:
                    continue
                if signo * (py - (my + mh / 2)) > mh * 0.4 and abs(px - (mx + mw / 2)) < mw * 0.45:
                    return True
            return False

        grupo = self.grupo_de.get(nodo)
        miembros = [n for n, g in self.grupo_de.items() if g == grupo] if grupo else [nodo]
        abajo = any(ocupado(m, 1) for m in miembros)
        arriba = any(ocupado(m, -1) for m in miembros)
        if not abajo:
            return "abajo"
        if not arriba:
            return "arriba"
        return "izquierda" if x + w / 2 < centro[0] else "derecha"

    def nodo(self, el: ET.Element, centro) -> ET.Element:
        nodo = el.get("data-id")
        visible, papel = EQUIPOS[nodo]
        for hijo in list(el):
            if hijo.tag in (q("rect"), q("text")):
                el.remove(hijo)
        celda = f"nodo:{nodo}"
        el.set("id", f"cell-{celda}")
        x, y, w, h = self.iconos[nodo]
        cx, cy = x + w / 2, y + h / 2
        direccion = self.textos.get(nodo, "")
        if direccion.startswith(f"{visible} · "):
            direccion = direccion[len(visible) + 3 :]
        lado = self.lado(nodo, centro)
        tam, tam_dir = 17, 13
        ancho = ancho_texto(visible, tam) + 14
        if lado == "abajo":
            px, py, ancla = cx, y + h + 16, "middle"
            dir_xy = (cx, py + 21)
        elif lado == "arriba":
            px, py, ancla = cx, y - 16, "middle"
            dir_xy = (cx, py - 21)
        elif lado == "izquierda":
            px, py, ancla = x - 14 - ancho / 2, cy - 8, "middle"
            dir_xy = (x - 14, cy + 14)
        else:
            px, py, ancla = x + w + 14 + ancho / 2, cy - 8, "middle"
            dir_xy = (x + w + 14, cy + 14)
        ET.SubElement(
            el,
            q("rect"),
            {
                "x": numero(px - ancho / 2),
                "y": numero(py - 12),
                "width": numero(ancho),
                "height": "24",
                "rx": "5",
                "fill": "#0b0e13",
                "fill-opacity": "0.85",
            },
        )
        el.append(texto(px, py, visible, tam=tam, ancla=ancla, peso="700"))
        if direccion:
            ancla_dir = {"izquierda": "end", "derecha": "start"}.get(lado, "middle")
            el.append(texto(*dir_xy, direccion, tam=tam_dir, color=TEXTO_SUAVE, ancla=ancla_dir, peso="500"))
        interfaces = "\n".join(
            f"{iface} → {EQUIPOS[otro][0]} {iface_otro}"
            for iface, otro, iface_otro in sorted(self.vecinos.get(nodo, []))
        )
        clic = "Clic: detalle del router" if nodo in ROUTERS_NUCLEO else "Clic: servicio y VRF de la sede"
        titulo(
            el,
            f"{visible} · {papel}" + (f" · {direccion}" if direccion else "")
            + f"\nContainerlab: {nodo} (clab-mpls-nos-{nodo})\n{interfaces}\n{clic}",
        )
        self.celdas[celda] = {"link": vinculo(self.url_nodo(nodo))}
        return el

    def puerto(self, burbuja: ET.Element) -> ET.Element:
        circulo = burbuja.find(q("circle"))
        numero_iface = burbuja.find(q("text"))
        numero_iface.attrib.pop("dominant-baseline", None)
        numero_iface.set("dy", "0.35em")
        numero_iface.set("font-size", "12")
        celda = circulo.get("data-cell-id")
        nodo, iface = celda.split(":")
        otro, iface_otro = next((o, io) for i, o, io in self.vecinos[nodo] if i == iface)
        cx, cy, r = self.puertos[celda]
        enlace = self.enlace_nucleo(nodo, otro)
        visible = f"{EQUIPOS[nodo][0]} {iface} → {EQUIPOS[otro][0]} {iface_otro}"
        circulo.set("stroke", FONDO)
        circulo.set("stroke-width", "1.2")
        if enlace is not None:
            circulo.set("fill", SIN_DATOS)
            medido = NUCLEO[enlace][2] == (nodo, iface)
            self.celdas[celda] = {
                "dataRef": f"puerto:{EQUIPOS[nodo][0]}:{iface}",
                "fillColor": {"thresholds": UMBRAL_PUERTO},
                "link": vinculo(url_enlace(enlace)),
            }
            nota = f"Estado OSPF visto en {EQUIPOS[nodo][0]}"
            if medido:
                nota += f"\nContador RX/TX de {enlace} en este puerto"
                burbuja.insert(
                    0,
                    ET.Element(
                        q("circle"),
                        {
                            "cx": numero(cx),
                            "cy": numero(cy),
                            "r": numero(r + 4.5),
                            "fill": "none",
                            "stroke": TEXTO,
                            "stroke-width": "2",
                        },
                    ),
                )
            titulo(burbuja, f"{visible}\n{nota}\nClic: interfaces, estado e histórico RX/TX")
        elif nodo in ("pe1", "pe2"):
            empresa, vrf = self.sede(self.grupo_de[otro])
            circulo.set("fill", SIN_DATOS)
            self.celdas[celda] = {
                "dataRef": f"bgp:{EQUIPOS[nodo][0]}:{vrf}",
                "fillColor": {"thresholds": UMBRAL_PUERTO},
                "link": vinculo(self.url_sede(self.grupo_de[otro])),
            }
            titulo(burbuja, f"{visible}\nSesión eBGP de {vrf} vista en {EQUIPOS[nodo][0]}")
        else:
            del circulo.attrib["id"]
            del circulo.attrib["data-cell-id"]
            circulo.set("fill", "#1b2029")
            circulo.set("stroke", "#9aa6b5")
            circulo.set("stroke-dasharray", "3 2.5")
            numero_iface.set("fill", "#c8d1dc")
            titulo(burbuja, f"{visible}\nSin medición: este equipo no se consulta")
        circulo.attrib.pop("class", None)
        return burbuja

    def leyenda(self, x0: float, x1: float, y: float) -> ET.Element:
        capa = ET.Element(q("g"), {"class": "mapa-leyenda"})
        tam = 14

        def linea(x, yy, color, guion="none", flecha=True, ancho=5):
            ET.SubElement(
                capa,
                q("path"),
                {
                    "d": f"M {numero(x)} {numero(yy)} L {numero(x + 18)} {numero(yy)} L {numero(x + 36)} {numero(yy)}",
                    "fill": "none",
                    "stroke": color,
                    "stroke-width": str(ancho),
                    "stroke-dasharray": guion,
                    **({"marker-mid": "url(#flecha-camino)"} if flecha else {}),
                },
            )
            return x + 44

        def punto(x, yy, color, borde=FONDO, guion="none", anillo=False):
            if anillo:
                ET.SubElement(
                    capa,
                    q("circle"),
                    {"cx": numero(x + 9), "cy": numero(yy), "r": "11", "fill": "none", "stroke": TEXTO, "stroke-width": "2"},
                )
            ET.SubElement(
                capa,
                q("circle"),
                {
                    "cx": numero(x + 9),
                    "cy": numero(yy),
                    "r": "7",
                    "fill": color,
                    "stroke": borde,
                    "stroke-width": "1.2",
                    "stroke-dasharray": guion,
                },
            )
            return x + 24

        def rotulo(x, yy, contenido, separacion=26):
            capa.append(texto(x, yy, contenido, tam=tam, color=TEXTO_SUAVE))
            return x + ancho_texto(contenido, tam) + separacion

        x = x0 + 4
        x = linea(x, y, PRINCIPAL)
        x = rotulo(x, y, "camino de PE1 a PE2: salto instalado en PE1", 18)
        x = linea(x, y, PRINCIPAL, "12 8")
        x = rotulo(x, y, "tramo inferido")
        x = linea(x, y, PRINCIPAL, flecha=False)
        x = rotulo(x, y, "principal", 12)
        x = linea(x, y, RESPALDO, flecha=False)
        x = rotulo(x, y, "respaldo", 12)
        x = linea(x, y, OTRO, flecha=False)
        x = rotulo(x, y, "otro camino")
        x = linea(x, y, DISPONIBLE, flecha=False)
        x = rotulo(x, y, "disponible, fuera del camino", 12)
        x = linea(x, y, FALLO, flecha=False)
        x = rotulo(x, y, "caído", 12)
        x = linea(x, y, "#3b4350", "3 7", flecha=False)
        rotulo(x, y, "sin datos")

        y2 = y + 24
        x = x0 + 4
        x = rotulo(x, y2, "Puertos:", 10)
        x = punto(x, y2, OK)
        x = rotulo(x, y2, "Full / Established", 14)
        x = punto(x, y2, FALLO)
        x = rotulo(x, y2, "caído o ausente", 14)
        x = punto(x, y2, SIN_DATOS)
        x = rotulo(x, y2, "sin datos", 14)
        x = punto(x, y2, "#1b2029", "#9aa6b5", "3 2.5")
        x = rotulo(x, y2, "sin medición", 14)
        x = punto(x, y2, SIN_DATOS, anillo=True)
        x = rotulo(x, y2, "contador RX/TX")
        x = linea(x, y2, "#1b8a5a", flecha=False, ancho=4)
        x = rotulo(x, y2, "acceso empresa A", 12)
        x = linea(x, y2, "#c45c26", flecha=False, ancho=4)
        x = rotulo(x, y2, "acceso empresa B (sin contador)")
        rotulo(x, y2, f"«{TRAFICO}», debajo, añade las tasas")
        return capa


def construir() -> tuple[str, str]:
    mapa = Mapa()
    svg = mapa.construir()
    config = {
        "cellIdPreamble": "cell-",
        "tagConfig": {
            "legend": [TRAFICO],
            "color": "#7eb6ff",
            # Elegir la etiqueta no atenúa ni resalta el resto del mapa.
            "highlightRgbFactor": 1,
            "lowlightAlphaFactor": 1,
            "condensed": True,
        },
        "cells": mapa.celdas,
    }
    # JSON es YAML válido. El documento empieza por «---»: sin él, el panel
    # 1.20.1 lo toma por una URL.
    return svg, "---\n" + json.dumps(config, ensure_ascii=False, indent=1) + "\n"


def objetivos(ds: dict, frescura: int) -> list[dict]:
    def uno(ref: str, expr: str, leyenda: str) -> dict:
        return {
            "refId": ref,
            "datasource": ds,
            "editorMode": "code",
            "expr": expr,
            "legendFormat": leyenda,
            "instant": False,
            "range": True,
            "interval": "15s",
            "exemplar": False,
            "format": "time_series",
        }

    def fresco(marca: str) -> str:
        return f"and on()\n((time() - {marca}) < {frescura})"

    return [
        uno("A", f"l3vpn_enlace_papel\n{fresco('l3vpn_camino_muestra_timestamp_seconds')}", "papel:{{enlace}}"),
        uno(
            "B",
            f"max by (enlace) (l3vpn_enlace_estado)\n{fresco('l3vpn_detalle_muestra_timestamp_seconds')}",
            "estado:{{enlace}}",
        ),
        uno(
            "C",
            'max by (router, interfaz) (l3vpn_ospf_vecino{inventario="si"})\n'
            + fresco("l3vpn_detalle_muestra_timestamp_seconds"),
            "puerto:{{router}}:{{interfaz}}",
        ),
        uno(
            "D",
            'max by (pe, vrf) (l3vpn_ebgp_sesion{inventario="si"})\n'
            + fresco("l3vpn_detalle_muestra_timestamp_seconds"),
            "bgp:{{pe}}:{{vrf}}",
        ),
        uno(
            "E",
            "sum by (enlace, sentido) (rate(l3vpn_enlace_bytes_total[1m])) * 8\n"
            + fresco("l3vpn_collector_muestra_timestamp_seconds"),
            "tasa:{{enlace}}:{{sentido}}",
        ),
        uno(
            "F",
            f"max by (enlace) (l3vpn_enlace_medicion)\n{fresco('l3vpn_collector_muestra_timestamp_seconds')}",
            "medicion:{{enlace}}",
        ),
    ]


ALTO = 19


def panel(ds: dict, frescura: int) -> dict:
    svg, config = construir()
    return {
        "id": 50,
        "type": "andrewbmchugh-flow-panel",
        "title": "Núcleo y sedes",
        "description": (
            "Topología de mpls-nos exportada del TopoViewer: los 12 equipos y los 13 enlaces, con las "
            "interfaces RouterOS en el tooltip. El trazo con flechas es el camino de PE1 a PE2: continuo "
            "si es el salto que PE1 tiene instalado, a rayas si el tramo se infiere de ese salto. Azul "
            "principal, morado respaldo, ámbar otro camino. Debajo, la línea del enlace: gris disponible, "
            "roja caído, punteada sin datos. Los puertos del núcleo llevan el estado OSPF de su extremo y "
            "los de acceso en PE1 y PE2 el eBGP; un puerto hueco no se mide. El anillo marca el puerto "
            "que cuenta RX y TX. «Mostrar tráfico» añade la tasa de cada sentido, medida en ese puerto. "
            "Clic en una sede: servicio y VRF. En un router: su detalle. En un enlace del núcleo: "
            "interfaces, estado e histórico RX/TX. El deslizador recorre las muestras de 15 s del rango."
        ),
        "transparent": True,
        "datasource": ds,
        "gridPos": {"h": ALTO, "w": 24, "x": 0, "y": 4},
        "interval": "15s",
        "targets": objetivos(ds, frescura),
        "options": {
            "svg": svg,
            "panelConfig": config,
            "siteConfig": "",
            "timeSliderEnabled": True,
            "testDataEnabled": False,
            "highlighterEnabled": True,
            "highlighterSelection": "",
            "panZoomEnabled": False,
            "animationControlEnabled": False,
        },
        "fieldConfig": {"defaults": {}, "overrides": []},
    }


if __name__ == "__main__":
    svg, config = construir()
    print(f"svg={len(svg)}B config={len(config)}B")

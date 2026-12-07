#!/usr/bin/env python3
"""Genera el JSON del tablero. Grafana lee el JSON, no este script."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import mapa_flujo

FRESCURA = 50
FRESCURA_RECURSOS = 120
DS = {"type": "prometheus", "uid": "prometheus"}
VERDE_A = "#1b8a5a"
NARANJA_B = "#c45c26"
OK = "#2e7d32"
FALLO = "#c62828"
AVISO = "#f9a825"
PRINCIPAL = "#005aff"
RESPALDO = "#6a1b9a"
NEUTRO = "#546e7a"

# Vistas que este laboratorio publica. Una adyacencia OSPF o LDP se cuenta
# en cada extremo, así que cinco enlaces del núcleo son diez vistas.
OSPF_VISTAS = 10
LDP_VISTAS = 10
VPN_SESIONES = 1
EBGP_SESIONES = 4

DESTINO = Path(__file__).resolve().parent / "dashboards" / "operacion-l3vpn.json"


def mapa(pares: list[tuple[int, str, str]]) -> list[dict]:
    opciones = {}
    for indice, (valor, texto, color) in enumerate(pares):
        opciones[str(valor)] = {"text": texto, "color": color, "index": indice}
    return [{"type": "value", "options": opciones}]


SERVICIO = mapa(
    [
        (1, "Disponible", OK),
        (0, "Sin respuesta", FALLO),
        (2, "Empresa incorrecta", AVISO),
    ]
)
CAMINO = mapa(
    [
        (1, "Principal", PRINCIPAL),
        (2, "Respaldo", RESPALDO),
        (3, "Otro camino", AVISO),
        (0, "Sin ruta", FALLO),
    ]
)
BFD = mapa([(1, "Establecido", OK), (0, "Caído", FALLO)])
ESTADO_TEXTO = [
    {
        "type": "regex",
        "options": {
            "pattern": "^(Full|OPERATIONAL|Established)$",
            "result": {"text": "$1", "color": OK, "index": 0},
        },
    },
    {
        "type": "regex",
        "options": {
            "pattern": ".+",
            "result": {"text": "$0", "color": FALLO, "index": 1},
        },
    },
]


def objetivo(ref: str, expr: str, leyenda: str, instantaneo: bool) -> dict:
    return {
        "refId": ref,
        "datasource": DS,
        "editorMode": "code",
        "expr": expr,
        "legendFormat": leyenda,
        "instant": instantaneo,
        "range": not instantaneo,
        "interval": "15s",
        "exemplar": False,
        "format": "time_series",
    }


def propiedad(ident: str, valor) -> dict:
    return {"id": ident, "value": valor}


def por_ref(ref: str, propiedades: list[dict]) -> dict:
    return {"matcher": {"id": "byFrameRefID", "options": ref}, "properties": propiedades}


def por_nombre(nombre: str, propiedades: list[dict]) -> dict:
    return {"matcher": {"id": "byName", "options": nombre}, "properties": propiedades}


def base(ident: int, tipo: str, titulo: str, x: int, y: int, w: int, h: int, descripcion: str) -> dict:
    return {
        "id": ident,
        "type": tipo,
        "title": titulo,
        "description": descripcion,
        "datasource": DS,
        "gridPos": {"h": h, "w": w, "x": x, "y": y},
        "transparent": False,
    }


def stat(ident, titulo, x, y, w, h, descripcion, objetivos, overrides, solo_valor=False) -> dict:
    panel = base(ident, "stat", titulo, x, y, w, h, descripcion)
    panel["targets"] = objetivos
    panel["options"] = {
        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
        "orientation": "horizontal",
        "textMode": "value" if solo_valor else "value_and_name",
        "colorMode": "background",
        "graphMode": "none",
        "justifyMode": "center",
        "wideLayout": True,
        "showPercentChange": False,
        "text": {"titleSize": 14, "valueSize": 28},
    }
    panel["fieldConfig"] = {
        "defaults": {
            "noValue": "Sin datos",
            "color": {"mode": "thresholds"},
            "thresholds": {"mode": "absolute", "steps": [{"color": NEUTRO, "value": None}]},
            "mappings": [],
        },
        "overrides": overrides,
    }
    return panel


def servicio(empresa: str) -> str:
    return (
        f'l3vpn_servicio_estado{{empresa="{empresa}"}}\n'
        f"and\n"
        f'((time() - l3vpn_servicio_muestra_timestamp_seconds{{empresa="{empresa}"}}) < {FRESCURA})'
    )


def latencia(empresa: str) -> str:
    return (
        f'(l3vpn_servicio_latencia_segundos{{empresa="{empresa}"}} * 1000)\n'
        f"and\n"
        f'((time() - l3vpn_servicio_muestra_timestamp_seconds{{empresa="{empresa}"}}) < {FRESCURA})'
    )


def edad(metrica: str) -> str:
    return f"((time() - {metrica}) < {FRESCURA})"


BFD_P1_P2 = 'l3vpn_bfd_estado{peer="10.0.24.1",interfaz="ether4"}'


def bfd_p1_p2() -> str:
    return f"{BFD_P1_P2}\nand on()\n{edad('l3vpn_bfd_muestra_timestamp_seconds')}"


def camino_estado() -> str:
    return (
        "max without (siguiente_salto, interfaz, extremo) (l3vpn_camino_estado)\n"
        f"and\n{edad('l3vpn_camino_muestra_timestamp_seconds')}"
    )


def tarjeta_empresa(ident, titulo, empresa, x, compacto=False) -> dict:
    quien = "pc-a" if empresa == "A" else "pc-b"
    vrf = "CUST · empresa A" if empresa == "A" else "CUST_B · empresa B"
    if compacto:
        panel = stat(
            ident,
            titulo,
            x,
            0,
            4,
            4,
            (
                f"Sonda HTTP de {quien} hacia 10.20.20.10:8080/salud. "
                "Disponible exige HTTP 200 de esta empresa. "
                "La latencia, en ms, solo existe si hubo respuesta: un guion no es 0 ms ni «Sin datos». "
                f"«Sin datos» es una muestra con más de {FRESCURA} s. "
                "Un clic abre la sonda, la latencia histórica, la duración y la ruta de esta empresa, "
                "con este intervalo."
            ),
            [
                objetivo("A", servicio(empresa), "Estado", True),
                objetivo("B", latencia(empresa), "Latencia", True),
            ],
            [
                por_ref("A", [propiedad("mappings", SERVICIO), propiedad("decimals", 0)]),
                por_ref(
                    "B",
                    [
                        propiedad("unit", "ms"),
                        propiedad("decimals", 0),
                        propiedad("noValue", "—"),
                        propiedad("color", {"mode": "fixed", "fixedColor": NEUTRO}),
                    ],
                ),
            ],
        )
        panel["options"]["colorMode"] = "value"
        panel["options"]["orientation"] = "vertical"
        panel["options"]["wideLayout"] = False
        panel["options"]["text"] = {"titleSize": 13, "valueSize": 16}
        panel["transparent"] = True
        panel["fieldConfig"]["defaults"]["links"] = [
            {
                "title": "Detalle de la empresa",
                "url": url_detalle("eBGP", "$__all", vrf, empresa=empresa),
                "targetBlank": False,
            }
        ]
        return panel
    panel = stat(
        ident,
        titulo,
        x,
        0,
        7,
        4,
        (
            f"Sonda de {quien} hacia 10.20.20.10:8080/salud, origen 10.10.10.10, VRF {'CUST' if empresa == 'A' else 'CUST_B'}. "
            "A y B usan esa misma IP. Disponible exige HTTP 200 y la empresa de esta sonda. "
            "HTTP 200 de la otra empresa es «Empresa incorrecta», no «Disponible». "
            "«Sin respuesta» es una sonda que sí se ejecutó y no obtuvo esa respuesta. "
            "La latencia, en ms, solo existe si hubo respuesta: un guion no es 0 ms ni «Sin datos». "
            f"«Sin datos» es una muestra con más de {FRESCURA} s. "
            "«En este estado ≥» es el tiempo que este colector lleva viendo el estado actual. "
            "Un reinicio del colector vuelve a empezar ese reloj; no es el tiempo real si el estado venía de antes."
        ),
        [
            objetivo("A", servicio(empresa), "Estado", True),
            objetivo("B", latencia(empresa), "Latencia", True),
            objetivo(
                "C",
                (
                    f'(time() - l3vpn_servicio_observado_desde_seconds{{empresa="{empresa}"}})\n'
                    f"and on(empresa)\n"
                    f'((time() - l3vpn_servicio_muestra_timestamp_seconds{{empresa="{empresa}"}}) < {FRESCURA})'
                ),
                "En este estado ≥",
                True,
            ),
        ],
        [
            por_ref("A", [propiedad("mappings", SERVICIO), propiedad("decimals", 0)]),
            por_ref(
                "B",
                [
                    propiedad("unit", "ms"),
                    propiedad("decimals", 0),
                    propiedad("noValue", "—"),
                    propiedad("color", {"mode": "fixed", "fixedColor": NEUTRO}),
                ],
            ),
            por_ref(
                "C",
                [
                    propiedad("unit", "dtdhms"),
                    propiedad("decimals", 0),
                    propiedad("noValue", "—"),
                    propiedad("color", {"mode": "fixed", "fixedColor": NEUTRO}),
                ],
            ),
        ],
    )
    panel["options"]["text"] = {"titleSize": 12, "valueSize": 18}
    return panel


def camino_activo(compacto=False) -> dict:
    estado = (
        "l3vpn_camino_estado\n"
        "and ignoring (siguiente_salto, interfaz, extremo)\n"
        f"((time() - l3vpn_camino_muestra_timestamp_seconds) < {FRESCURA})"
    )
    # Sumar 0 copia el salto y la interfaz a la métrica sin cambiar el costo.
    costo = (
        "(\n"
        "  l3vpn_camino_metrica\n"
        "  + on() group_left(siguiente_salto, interfaz)\n"
        "  (l3vpn_camino_estado * 0)\n"
        ")\n"
        "and ignoring (siguiente_salto, interfaz)\n"
        f"((time() - l3vpn_camino_muestra_timestamp_seconds) < {FRESCURA})"
    )
    ancho, alto = (4, 4) if compacto else (10, 4)
    panel = stat(
        4,
        "Camino PE1 → PE2" if compacto else "Camino de PE1 a PE2",
        8 if compacto else 14,
        0,
        ancho,
        alto,
        (
            "Ruta OSPF instalada en PE1 hacia 10.255.255.3/32. "
            "Principal es PE1 → P1 → P2 → PE2, costo 31, salto 10.0.12.1, ether3. "
            "Respaldo es PE1 → P2 → PE2, costo 71, salto 10.0.14.1, ether4. "
            "Otro camino conserva el salto y la interfaz reales: el costo 101 también sale por ether3 "
            "y en ese caso el recorrido es PE1 → P1 → PE2. La interfaz sola no identifica el camino. "
            "Sin ruta no tiene costo. Sin datos es una muestra ausente, no una ruta retirada. "
            "«En este estado ≥» es el tiempo que este colector lleva viendo la clase actual."
        ),
        [
            objetivo("A", estado, "{{extremo}} · {{siguiente_salto}} · {{interfaz}}", True),
            objetivo("B", costo, "Costo", True),
            objetivo(
                "C",
                "(time() - l3vpn_camino_observado_desde_seconds)\n"
                "and\n"
                f"((time() - l3vpn_camino_muestra_timestamp_seconds) < {FRESCURA})",
                "En este estado ≥",
                True,
            ),
        ],
        [
            por_ref("A", [propiedad("mappings", CAMINO), propiedad("decimals", 0)]),
            # Grafana 11 ancla un byRegexp que no empieza por «/», así que el
            # nombre visible se compara entero con byName.
            por_nombre("P1 · 10.0.12.1 · ether3", [propiedad("displayName", "10.0.12.1 · ether3")]),
            por_nombre("P2 · 10.0.14.1 · ether4", [propiedad("displayName", "10.0.14.1 · ether4")]),
            por_nombre("otro · 10.0.12.1 · ether3", [propiedad("displayName", "10.0.12.1 · ether3")]),
            por_nombre("ninguno · — · —", [propiedad("displayName", "sin salto")]),
            por_ref(
                "B",
                [
                    propiedad("decimals", 0),
                    propiedad("noValue", "—"),
                    propiedad("color", {"mode": "fixed", "fixedColor": NEUTRO}),
                ],
            ),
            por_ref(
                "C",
                [
                    propiedad("unit", "dtdhms"),
                    propiedad("decimals", 0),
                    propiedad("noValue", "—"),
                    propiedad("color", {"mode": "fixed", "fixedColor": NEUTRO}),
                ],
            ),
        ],
    )
    panel["options"]["text"] = {"titleSize": 14, "valueSize": 18}
    if compacto:
        panel["targets"] = panel["targets"][:2]
        panel["fieldConfig"]["overrides"] = [
            item
            for item in panel["fieldConfig"]["overrides"]
            if not (
                item.get("matcher", {}).get("id") == "byFrameRefID" and item["matcher"].get("options") == "C"
            )
        ]
        panel["options"]["colorMode"] = "value"
        panel["options"]["textMode"] = "value_and_name"
        panel["options"]["orientation"] = "vertical"
        panel["options"]["wideLayout"] = False
        panel["options"]["text"] = {"titleSize": 13, "valueSize": 16}
        panel["transparent"] = True
        panel["fieldConfig"]["defaults"]["links"] = [
            {
                "title": "Ruta 10.20.20.0/24",
                "url": url_detalle("$__all", "PE1", "$__all", 40),
                "targetBlank": False,
            }
        ]
    return panel


def marca_detalle() -> str:
    return f"(((time() - l3vpn_detalle_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)"


def cuenta_valor(metrica: str, valor: int) -> str:
    """Cuenta filas del inventario. Si no hay muestra, la consulta queda vacía."""
    marca = marca_detalle()
    serie = f'{metrica}{{inventario="si"}}'
    return (
        f"(count(({serie} == {valor}) * on() group_left() {marca}) or (count({serie} * on() group_left() {marca}) * 0))\n"
        f"and count({serie} * on() group_left() {marca})"
    )


def cuenta_revisar(metrica: str) -> str:
    marca = marca_detalle()
    serie = f'{metrica}{{inventario="si"}}'
    partes = " + ".join(
        f"(count(({serie} == {valor}) * on() group_left() {marca}) or vector(0))" for valor in (0, 2, 3)
    )
    return f"({partes}) and count({serie} * on() group_left() {marca})"


def url_detalle(
    protocolo: str,
    router: str,
    vrf: str,
    panel: int | None = None,
    empresa: str | None = None,
) -> str:
    consulta = [
        "orgId=1",
        f"var-protocolo={quote(protocolo, safe='$')}",
        f"var-router={quote(router, safe='$')}",
        f"var-vrf={quote(vrf, safe='$')}",
        "${__url_time_range}",
    ]
    if panel is not None:
        consulta.insert(1, f"viewPanel={panel}")
    if empresa is not None:
        consulta.append(f"var-empresa={quote(empresa, safe='$')}")
    return "/d/l3vpn-detalle?" + "&".join(consulta)


def enlace_detalle(protocolo: str) -> str:
    return url_detalle(protocolo, "$__all", "$__all")


def plano(ident, titulo, x, metrica, esperado, protocolo, descripcion, compacto=False, ancho=None) -> dict:
    consultas = [objetivo("A", cuenta_valor(metrica, 1), "operativas" if compacto else "Operativas", True)]
    if not compacto:
        consultas.append(objetivo("B", cuenta_revisar(metrica), "A revisar", True))
    panel = stat(
        ident,
        titulo,
        x,
        0 if compacto else 4,
        ancho if ancho is not None else (3 if compacto else 6),
        4 if compacto else 3,
        descripcion,
        consultas,
        [
            # Grafana antepone un espacio al sufijo: se lee «10 / 10».
            por_ref("A", [propiedad("unit", f"suffix:/ {esperado}")]),
            por_ref(
                "B",
                [
                    propiedad(
                        "thresholds",
                        {
                            "mode": "absolute",
                            "steps": [
                                {"color": NEUTRO, "value": None},
                                {"color": FALLO, "value": 1},
                            ],
                        },
                    ),
                    propiedad("color", {"mode": "thresholds"}),
                ],
            )
        ],
    )
    panel["options"]["text"] = {"titleSize": 12 if compacto else 13, "valueSize": 16 if compacto else 22}
    if compacto:
        panel["options"]["colorMode"] = "value"
        panel["options"]["textMode"] = "value_and_name"
        panel["transparent"] = True
        panel["fieldConfig"]["overrides"] = [panel["fieldConfig"]["overrides"][0]]
    panel["fieldConfig"]["defaults"]["decimals"] = 0
    panel["fieldConfig"]["defaults"]["thresholds"] = {
        "mode": "absolute",
        "steps": [
            {"color": NEUTRO, "value": None},
            {"color": FALLO, "value": 0},
            {"color": OK, "value": esperado},
        ],
    }
    panel["fieldConfig"]["defaults"]["links"] = [
        {"title": f"Detalle de {protocolo}", "url": enlace_detalle(protocolo), "targetBlank": False}
    ]
    return panel


def cronologia() -> dict:
    panel = base(
        6,
        "state-timeline",
        "Servicio, BFD y camino",
        0,
        5 + mapa_flujo.ALTO,
        24,
        5,
        (
            "Las cuatro filas comparten el eje. El texto y el color son los de las tarjetas: "
            "Disponible, Sin respuesta, Empresa incorrecta, Establecido, Caído, Principal, Respaldo, "
            "Otro camino y Sin ruta. Un cambio a Respaldo con las dos sondas en Disponible es un corte "
            "del enlace en el que el servicio siguió. Si una sonda falla en ese intervalo, su fila dice "
            "Sin respuesta. Un hueco es una muestra que no llegó; no se pinta como caída. "
            "Cada bloque es una muestra de 15 s: la marca no es el instante del evento. "
            "La fila BFD es la observación de P1 hacia P2: vecino 10.0.24.1 por ether4."
        ),
    )
    panel["targets"] = [
        objetivo("A", servicio("A"), "Sucursal A", False),
        objetivo("B", servicio("B"), "Sucursal B", False),
        objetivo("C", bfd_p1_p2(), "BFD P1 — P2", False),
        objetivo("D", camino_estado(), "Camino de PE1", False),
    ]
    panel["options"] = {
        "mergeValues": True,
        "showValue": "always",
        "alignValue": "left",
        "rowHeight": 0.85,
        "legend": {"displayMode": "list", "placement": "bottom", "showLegend": False},
        "tooltip": {"mode": "single", "sort": "none"},
    }
    panel["fieldConfig"] = {
        "defaults": {
            "noValue": "Sin datos",
            "decimals": 0,
            "color": {"mode": "palette-classic"},
            "thresholds": {"mode": "absolute", "steps": [{"color": NEUTRO, "value": None}]},
            "custom": {
                "fillOpacity": 80,
                "spanNulls": False,
                "insertNulls": 20000,
                "lineWidth": 0,
                "hideFrom": {"tooltip": False, "viz": False, "legend": False},
            },
        },
        "overrides": [
            por_ref("A", [propiedad("mappings", SERVICIO), propiedad("displayName", "Sucursal A")]),
            por_ref("B", [propiedad("mappings", SERVICIO), propiedad("displayName", "Sucursal B")]),
            por_ref("C", [propiedad("mappings", BFD), propiedad("displayName", "BFD P1 — P2")]),
            por_ref("D", [propiedad("mappings", CAMINO), propiedad("displayName", "Camino de PE1")]),
        ],
    }
    return panel


def serie(ident, titulo, y, h, descripcion, objetivos, overrides, unidad, decimales, insertar=20000) -> dict:
    panel = base(ident, "timeseries", titulo, 0, y, 24, h, descripcion)
    panel["targets"] = objetivos
    panel["options"] = {
        "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True, "calcs": []},
        "tooltip": {"mode": "multi", "sort": "none"},
        "timezone": ["America/Mexico_City"],
    }
    panel["fieldConfig"] = {
        "defaults": {
            "noValue": "Sin datos",
            "unit": unidad,
            "min": 0,
            "color": {"mode": "palette-classic"},
            "custom": {
                "drawStyle": "line",
                "lineInterpolation": "linear",
                "lineWidth": 2,
                "fillOpacity": 15,
                "gradientMode": "none",
                "spanNulls": False,
                "insertNulls": insertar,
                "showPoints": "auto",
                "pointSize": 5,
                "stacking": {"mode": "none", "group": "A"},
                "axisPlacement": "auto",
                "axisLabel": "",
                "axisColorMode": "text",
                "scaleDistribution": {"type": "linear"},
                "hideFrom": {"tooltip": False, "viz": False, "legend": False},
                "thresholdsStyle": {"mode": "off"},
            },
            "thresholds": {"mode": "absolute", "steps": [{"color": NEUTRO, "value": None}]},
        },
        "overrides": overrides,
    }
    if decimales is not None:
        panel["fieldConfig"]["defaults"]["decimals"] = decimales
    return panel


def latencia_de_empresa() -> str:
    return (
        '(l3vpn_servicio_latencia_segundos{empresa=~"$empresa"} * 1000)\n'
        "and on(empresa)\n"
        f'((time() - l3vpn_servicio_muestra_timestamp_seconds{{empresa=~"$empresa"}}) < {FRESCURA})'
    )


def servicio_var() -> str:
    return (
        'l3vpn_servicio_estado{empresa=~"$empresa"}\n'
        "and on(empresa)\n"
        f'((time() - l3vpn_servicio_muestra_timestamp_seconds{{empresa=~"$empresa"}}) < {FRESCURA})'
    )


def segundos_empresa(valor: int) -> str:
    # or on() no añade un cero sin empresa: or a secas sí, porque las etiquetas no coinciden.
    return (
        "(sum by (empresa) (count_over_time("
        f"((({servicio_var()}) == {valor})[$__range:15s]))) or on() vector(0)) * 15"
    )


def hueco_empresa() -> str:
    return (
        "clamp_min(($__range_s / 15) - (sum by (empresa) (count_over_time("
        f"(({servicio_var()})[$__range:15s]))) or on() vector(0)), 0) * 15"
    )


def sonda_empresa() -> dict:
    panel = stat(
        61,
        "Sonda HTTP",
        0,
        0,
        8,
        4,
        "Sonda de la empresa elegida hacia 10.20.20.10:8080/salud. "
        "Disponible exige HTTP 200 de esa empresa. "
        "La latencia, en ms, solo existe si hubo respuesta: un guion no es 0 ms. "
        f"«Sin datos» es una muestra con más de {FRESCURA} s.",
        [
            objetivo("A", servicio_var(), "Estado · {{empresa}}", True),
            objetivo("B", latencia_de_empresa(), "Latencia · {{empresa}}", True),
        ],
        [
            por_ref("A", [propiedad("mappings", SERVICIO), propiedad("decimals", 0)]),
            por_ref(
                "B",
                [
                    propiedad("unit", "ms"),
                    propiedad("decimals", 0),
                    propiedad("noValue", "—"),
                    propiedad("color", {"mode": "fixed", "fixedColor": NEUTRO}),
                ],
            ),
        ],
    )
    panel["options"]["colorMode"] = "value"
    panel["options"]["text"] = {"titleSize": 13, "valueSize": 18}
    return panel


def duracion_empresa() -> dict:
    nota = (
        "Tiempo de la empresa elegida dentro de la ventana. "
        "Cada muestra de 15 s suma 15 s al estado que tenía. "
        f"Una lectura con más de {FRESCURA} s y los huecos cuentan como «Sin datos»."
    )
    panel = duracion(
        60,
        "Duración por estado",
        8,
        16,
        nota,
        [
            objetivo("A", segundos_empresa(1), "Disponible · {{empresa}}", True),
            objetivo("B", segundos_empresa(0), "Sin respuesta · {{empresa}}", True),
            objetivo("C", segundos_empresa(2), "Empresa incorrecta · {{empresa}}", True),
            objetivo("D", hueco_empresa(), "Sin datos · {{empresa}}", True),
        ],
    )
    panel["gridPos"] = {"h": 4, "w": 16, "x": 8, "y": 0}
    return panel


def latencia_panel() -> dict:
    return serie(
        7,
        "Latencia HTTP",
        4,
        6,
        "Milisegundos de la empresa elegida, con la resolución de 15 s. "
        "Verde, sucursal A. Naranja, sucursal B. "
        "Un hueco es una sonda sin latencia: no se dibuja como 0 ms. "
        f"«Sin datos» es una muestra con más de {FRESCURA} s.",
        [objetivo("A", latencia_de_empresa(), "Sucursal {{empresa}}", False)],
        [
            por_nombre("Sucursal A", [propiedad("color", {"mode": "fixed", "fixedColor": VERDE_A})]),
            por_nombre("Sucursal B", [propiedad("color", {"mode": "fixed", "fixedColor": NARANJA_B})]),
        ],
        "ms",
        0,
    )


def caudal_de(enlace: str, sentido: str | None = None) -> str:
    """Bit/s de un extremo. -1 significa que ese extremo no publicó contador.

    Sin sentido suma RX y TX. Con sentido deja cada dirección en su serie.
    """
    filtro = f'enlace="{enlace}"' if sentido is None else f'enlace="{enlace}",sentido="{sentido}"'
    return (
        "(\n"
        f"  (sum(rate(l3vpn_enlace_bytes_total{{{filtro}}}[1m])) * 8)\n"
        "  or\n"
        f'  ((l3vpn_enlace_medicion{{enlace="{enlace}"}} == 0) * -1)\n'
        ")\n"
        "and on()\n"
        f"(((time() - l3vpn_collector_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)"
    )


def caudal_ahora() -> list:
    """Dos cifras grandes, como la tarjeta de tráfico del laboratorio de telemetría."""
    nota = (
        "Suma de RX y TX del extremo que mide, media de un minuto, en bit/s. "
        "No se suma el contador del otro extremo. "
        "La licencia gratuita de CHR limita cada interfaz a 1 Mbit/s: "
        "ámbar a partir de 500 kbit/s y rojo a partir de 900 kbit/s. "
        "Un pedido HTTP cabe muy por debajo de ese tope. "
        f"Sin datos si la muestra del colector tiene más de {FRESCURA} s."
    )
    umbral = {
        "mode": "absolute",
        "steps": [
            {"color": NEUTRO, "value": None},
            {"color": OK, "value": 1000},
            {"color": AVISO, "value": 500000},
            {"color": FALLO, "value": 900000},
        ],
    }
    tarjetas = []
    for ident, titulo, x, enlace in (
        (9, "Caudal PE1 — P1", 0, "PE1 — P1"),
        (10, "Caudal PE1 — P2", 12, "PE1 — P2"),
    ):
        panel = stat(
            ident,
            titulo,
            x,
            40,
            12,
            4,
            nota + (" Camino principal, ether3." if ident == 9 else " Atajo, ether4."),
            [objetivo("A", caudal_de(enlace), "RX+TX", True)],
            [],
            solo_valor=True,
        )
        panel["options"]["colorMode"] = "value"
        panel["options"]["graphMode"] = "area"
        panel["options"]["text"] = {"titleSize": 14, "valueSize": 32}
        panel["fieldConfig"]["defaults"]["unit"] = "bps"
        panel["fieldConfig"]["defaults"]["decimals"] = 1
        panel["fieldConfig"]["defaults"]["noValue"] = "Sin datos"
        panel["fieldConfig"]["defaults"]["mappings"] = [
            {"type": "value", "options": {"-1": {"text": "Sin medición", "color": NEUTRO}}}
        ]
        panel["fieldConfig"]["defaults"]["thresholds"] = umbral
        tarjetas.append(panel)
    return tarjetas


def trafico_panel() -> dict:
    panel = serie(
        8,
        "Caudal del núcleo en PE1",
        44,
        8,
        "RX y TX por separado, un extremo por enlace. "
        "La leyenda dice qué router mide y qué interfaz es. "
        "No se suma el extremo contrario. "
        "Si una interfaz no tiene contador, no aparece aquí: su tarjeta dice Sin medición. "
        "Sin datos es una muestra del colector con más de "
        f"{FRESCURA} s. La licencia gratuita de CHR corta cada interfaz en 1 Mbit/s.",
        [
            objetivo(
                "A",
                "(\n"
                "  sum by (enlace, sentido) (rate(l3vpn_enlace_bytes_total[1m])) * 8\n"
                ")\n"
                "* on() group_left()\n"
                f"(((time() - l3vpn_collector_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)",
                "{{enlace}} · {{extremo}} {{interfaz}} · {{sentido}}",
                False,
            )
        ],
        [
            por_nombre(nombre, [propiedad("color", {"mode": "fixed", "fixedColor": color})])
            for nombre, color in (
                ("PE1 — P1 · PE1 ether3 · rx", PRINCIPAL),
                ("PE1 — P1 · PE1 ether3 · tx", "#4fc3f7"),
                ("P1 — P2 · P1 ether4 · rx", PRINCIPAL),
                ("P1 — P2 · P1 ether4 · tx", "#4fc3f7"),
                ("P2 — PE2 · P2 ether3 · rx", PRINCIPAL),
                ("P2 — PE2 · P2 ether3 · tx", "#4fc3f7"),
                ("PE1 — P2 · PE1 ether4 · rx", RESPALDO),
                ("PE1 — P2 · PE1 ether4 · tx", "#ce93d8"),
                ("P1 — PE2 · P1 ether3 · rx", AVISO),
                ("P1 — PE2 · P1 ether3 · tx", "#ffe082"),
            )
        ],
        "bps",
        None,
    )
    panel["options"]["legend"] = {
        "displayMode": "table",
        "placement": "right",
        "showLegend": True,
        "calcs": ["lastNotNull", "max"],
        "sortBy": "Last *",
        "sortDesc": True,
    }
    panel["options"]["tooltip"] = {"mode": "multi", "sort": "desc"}
    panel["fieldConfig"]["defaults"]["custom"]["fillOpacity"] = 8
    return panel


def tabla(ident, titulo, x, expr, descripcion, renombres, orden) -> dict:
    panel = base(ident, "table", titulo, x, 31, 6, 8, descripcion)
    panel["targets"] = [{**objetivo("A", expr, "", True), "format": "table", "instant": True}]
    panel["options"] = {
        "showHeader": True,
        "sortBy": [{"displayName": orden[0], "desc": False}],
        "footer": {"show": False},
        "cellHeight": "sm",
    }
    panel["transformations"] = [
        {"id": "labelsToFields", "options": {"mode": "columns"}},
        {
            "id": "organize",
            "options": {
                "excludeByName": {
                    "Time": True,
                    "Value": True,
                    "__name__": True,
                    "job": True,
                    "instance": True,
                },
                "renameByName": renombres,
                "indexByName": {nombre: indice for indice, nombre in enumerate(orden)},
            },
        },
    ]
    panel["fieldConfig"] = {
        "defaults": {
            "noValue": "Sin datos",
            "custom": {"align": "auto", "filterable": False, "inspect": False},
        },
        "overrides": [
            por_nombre(
                "Estado",
                [
                    propiedad("mappings", ESTADO_TEXTO),
                    propiedad("custom.cellOptions", {"type": "color-text"}),
                    propiedad("color", {"mode": "thresholds"}),
                ],
            )
        ],
    }
    return panel


def detalle_expr(nombre: str) -> str:
    return (
        f"l3vpn_{nombre}\n"
        "* on() group_left()\n"
        f"(((time() - l3vpn_detalle_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)"
    )


def anotacion(nombre: str, expr: str, color: str) -> dict:
    return {
        "datasource": DS,
        "enable": True,
        "expr": expr,
        "hide": True,
        "iconColor": color,
        "name": nombre,
        "step": "15s",
        "textFormat": "Primera muestra de 15 s que detectó el cambio. No es el instante del evento.",
        "titleFormat": nombre,
        "useValueForTime": False,
    }


def envoltura(uid: str, titulo: str, descripcion: str, paneles: list, enlaces: list, variables: list | None = None, refresco: str = "15s", anotaciones: list | None = None) -> dict:
    return {
        "uid": uid,
        "title": titulo,
        "description": descripcion,
        "tags": ["l3vpn"],
        "timezone": "America/Mexico_City",
        "editable": False,
        "graphTooltip": 1,
        "liveNow": False,
        "refresh": refresco,
        "schemaVersion": 39,
        "version": 1,
        "fiscalYearStartMonth": 0,
        "time": {"from": "now-15m", "to": "now"},
        "timepicker": {"refresh_intervals": ["15s", "30s", "1m", "5m", "15m", "1h"], "hidden": False},
        "annotations": {
            "list": [
                {
                    "builtIn": 1,
                    "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                    "enable": True,
                    "hide": True,
                    "iconColor": "rgba(0, 211, 255, 1)",
                    "name": "Annotations & Alerts",
                    "type": "dashboard",
                },
                *(anotaciones or []),
            ]
        },
        "templating": {"list": variables or []},
        "links": enlaces,
        "panels": paneles,
    }


def enlace_dashboard(titulo: str, url: str) -> dict:
    return {
        "title": titulo,
        "type": "link",
        "icon": "apps",
        "tooltip": titulo,
        "url": url,
        "targetBlank": False,
        "keepTime": True,
        "includeVars": False,
        "asDropdown": False,
    }


def segundos_de(selector: str) -> str:
    return f"(sum(count_over_time(({selector})[$__range:15s])) or vector(0)) * 15"


def hueco_de(selector: str, series: int) -> str:
    return (
        f"clamp_min(({series} * $__range_s / 15) - (sum(count_over_time(({selector})[$__range:15s])) or vector(0)), 0) * 15"
    )


def duracion(ident, titulo, x, w, descripcion, objetivos) -> dict:
    panel = stat(ident, titulo, x, 15, w, 5, descripcion, objetivos, [])
    panel["fieldConfig"]["defaults"]["unit"] = "dtdhms"
    panel["fieldConfig"]["defaults"]["decimals"] = 0
    panel["fieldConfig"]["defaults"]["noValue"] = "0"
    panel["options"]["text"] = {"titleSize": 12, "valueSize": 16}
    panel["options"]["colorMode"] = "none"
    return panel


def tiempos() -> list:
    nota = (
        "Cada muestra de 15 s suma 15 s al estado que tenía. "
        f"Se aplica la misma frescura que en la cronología: una lectura con más de {FRESCURA} s "
        "y los huecos cuentan como «Sin datos». "
        "La retención es de 6 h: una ventana más larga se queda sin historia."
    )
    sonda_a = f"({servicio('A')})"
    sonda_b = f"({servicio('B')})"
    bfd = f"({bfd_p1_p2()})"
    camino = f"({camino_estado()})"
    return [
        duracion(
            20,
            "Sucursal A en el intervalo",
            0,
            6,
            nota,
            [
                objetivo("A", segundos_de(sonda_a + " == 1"), "Disponible", True),
                objetivo("B", segundos_de(sonda_a + " == 0"), "Sin respuesta", True),
                objetivo("C", segundos_de(sonda_a + " == 2"), "Empresa incorrecta", True),
                objetivo("D", hueco_de(sonda_a, 1), "Sin datos", True),
            ],
        ),
        duracion(
            21,
            "Sucursal B en el intervalo",
            6,
            6,
            nota,
            [
                objetivo("A", segundos_de(sonda_b + " == 1"), "Disponible", True),
                objetivo("B", segundos_de(sonda_b + " == 0"), "Sin respuesta", True),
                objetivo("C", segundos_de(sonda_b + " == 2"), "Empresa incorrecta", True),
                objetivo("D", hueco_de(sonda_b, 1), "Sin datos", True),
            ],
        ),
        duracion(
            22,
            "BFD P1–P2 en el intervalo",
            12,
            6,
            "Solo la observación de P1 hacia P2: vecino 10.0.24.1, interfaz ether4. "
            "Las seis observaciones BFD, con el tiempo que publica RouterOS, están en el detalle. " + nota,
            [
                objetivo("A", segundos_de(bfd + " == 1"), "Establecido", True),
                objetivo("B", segundos_de(bfd + " == 0"), "Caído", True),
                objetivo("C", hueco_de(bfd, 1), "Sin datos", True),
            ],
        ),
        duracion(
            23,
            "Camino de PE1 en el intervalo",
            18,
            6,
            "Principal, respaldo, otro camino y sin ruta, más los huecos. " + nota,
            [
                objetivo("A", segundos_de(camino + " == 1"), "Principal", True),
                objetivo("B", segundos_de(camino + " == 2"), "Respaldo", True),
                objetivo("C", segundos_de(camino + " == 3"), "Otro camino", True),
                objetivo("D", segundos_de(camino + " == 0"), "Sin ruta", True),
                objetivo("E", hueco_de(camino, 1), "Sin datos", True),
            ],
        ),
    ]


ESTADO_ENLACE = mapa(
    [
        (1, "disponible", OK),
        (0, "caído", FALLO),
        (3, "Sin datos", NEUTRO),
    ]
)
EN_CAMINO = mapa(
    [
        (1, "en el camino", PRINCIPAL),
        (0, "fuera del camino", NEUTRO),
    ]
)


# Extremos OSPF y el extremo que publica el contador. El otro no se suma.
INTERFACES = {
    "PE1 — P1": ("PE1 ether3", "P1 ether2", "PE1 ether3"),
    "P1 — P2": ("P1 ether4", "P2 ether2", "P1 ether4"),
    "P2 — PE2": ("P2 ether3", "PE2 ether4", "P2 ether3"),
    "PE1 — P2": ("PE1 ether4", "P2 ether4", "PE1 ether4"),
    "P1 — PE2": ("P1 ether3", "PE2 ether2", "P1 ether3"),
}


def _caudal_campos() -> list[dict]:
    return [
        propiedad("unit", "bps"),
        propiedad("decimals", 1),
        propiedad("noValue", "Sin datos"),
        propiedad(
            "mappings",
            [{"type": "value", "options": {"-1": {"text": "Sin medición", "color": NEUTRO}}}],
        ),
    ]


def enlace_nucleo(ident, titulo, x, w, nombre, con_bfd: bool) -> dict:
    extremo_a, extremo_b, medido = INTERFACES[nombre]
    estado = (
        f'l3vpn_enlace_estado{{enlace="{nombre}"}}\n'
        "and ignoring (enlace, papel, trafico)\n"
        f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})"
    )
    activo = (
        f'l3vpn_enlace_en_camino{{enlace="{nombre}"}}\n'
        "and ignoring (enlace, origen)\n"
        f"((time() - l3vpn_camino_muestra_timestamp_seconds) < {FRESCURA})"
    )
    objetivos = [
        objetivo("A", estado, "Enlace", True),
        objetivo("B", activo, "{{origen}}", True),
        objetivo("C", caudal_de(nombre, "rx"), f"RX · {medido}", True),
        objetivo("D", caudal_de(nombre, "tx"), f"TX · {medido}", True),
    ]
    cambios = [
        por_ref("A", [propiedad("mappings", ESTADO_ENLACE), propiedad("decimals", 0)]),
        por_ref("B", [propiedad("mappings", EN_CAMINO), propiedad("decimals", 0)]),
        por_ref("C", _caudal_campos()),
        por_ref("D", _caudal_campos()),
    ]
    nota = (
        f"Interfaces {extremo_a} y {extremo_b}. "
        f"RX y TX son el contador de {medido}; el otro extremo no se suma. "
        "«disponible» exige Full en los dos extremos OSPF. "
        "Instalado es el salto que sale de PE1; inferido es el tramo que se deduce. "
        "Sin medición: esa interfaz no publicó contador. Sin datos: la muestra venció."
    )
    panel = stat(ident, f"{titulo} · {extremo_a} / {extremo_b}", x, 21, w, 4, nota, objetivos, cambios)
    panel["options"]["colorMode"] = "value"
    panel["options"]["text"] = {"titleSize": 12, "valueSize": 16}
    panel["links"] = [
        {"title": "Vecinos OSPF de los dos extremos", "url": url_detalle("OSPF", "$__all", "núcleo"), "targetBlank": False},
        {"title": "Historial RX/TX", "url": url_detalle("OSPF", "$__all", "núcleo", 8), "targetBlank": False},
    ]
    if con_bfd:
        panel["links"].append(
            {"title": "Sesiones BFD", "url": url_detalle("BFD", "$__all", "núcleo"), "targetBlank": False}
        )
    return panel


def mapa_nucleo() -> list:
    return [
        enlace_nucleo(30, "PE1 — P1", 0, 5, "PE1 — P1", True),
        enlace_nucleo(31, "P1 — P2", 5, 5, "P1 — P2", True),
        enlace_nucleo(32, "P2 — PE2", 10, 5, "P2 — PE2", True),
        enlace_nucleo(33, "PE1 — P2", 15, 5, "PE1 — P2", False),
        enlace_nucleo(34, "P1 — PE2", 20, 4, "P1 — PE2", False),
    ]


def rutas_vrf() -> dict:
    consulta = (
        'l3vpn_vrf_ruta{prefijo="10.20.20.0/24",vrf=~"$vrf"}\n'
        "and ignoring (vrf, prefijo, siguiente_salto, interfaz, etiqueta_transporte, etiqueta_vpn, salto_bgp, estado)\n"
        f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})"
    )
    panel = base(
        40,
        "table",
        "Ruta 10.20.20.0/24 en PE1",
        0,
        24,
        24,
        6,
        "Comparación de la misma red en CUST y CUST_B. "
        "El salto y las etiquetas salen de la tabla de reenvío de RouterOS en cada muestra. "
        "Si hay dos etiquetas, la primera es de transporte y la última de VPN. "
        "RouterOS 7.24.5 no publica la edad de esa ruta: esa celda queda vacía.",
    )
    panel["targets"] = [{**objetivo("A", consulta, "", True), "format": "table", "instant": True}]
    panel["options"] = {
        "showHeader": True,
        "sortBy": [{"displayName": "VRF", "desc": False}],
        "footer": {"show": False},
        "cellHeight": "sm",
    }
    panel["transformations"] = [
        {"id": "labelsToFields", "options": {"mode": "columns"}},
        {
            "id": "organize",
            "options": {
                "excludeByName": {
                    "Time": True,
                    "Value": True,
                    "__name__": True,
                    "job": True,
                    "instance": True,
                    "prefijo": True,
                },
                "renameByName": {
                    "vrf": "VRF",
                    "siguiente_salto": "Siguiente salto",
                    "interfaz": "Interfaz",
                    "etiqueta_transporte": "Etiqueta de transporte",
                    "etiqueta_vpn": "Etiqueta VPN",
                    "salto_bgp": "Salto BGP",
                    "estado": "Estado",
                },
                # organize ordena por el nombre de entrada, antes de renombrar.
                "indexByName": {
                    "vrf": 0,
                    "estado": 1,
                    "etiqueta_transporte": 2,
                    "etiqueta_vpn": 3,
                    "salto_bgp": 4,
                    "siguiente_salto": 5,
                    "interfaz": 6,
                },
            },
        },
    ]
    panel["fieldConfig"] = {
        "defaults": {"noValue": "Sin datos", "custom": {"align": "auto", "filterable": False, "inspect": False}},
        "overrides": [
            por_nombre(
                "Estado",
                [
                    propiedad(
                        "mappings",
                        [
                            {"type": "value", "options": {"instalada": {"text": "instalada", "color": OK}}},
                            {"type": "value", "options": {"ausente": {"text": "ausente", "color": FALLO}}},
                            {"type": "value", "options": {"sin datos": {"text": "Sin datos", "color": NEUTRO}}},
                        ],
                    ),
                    propiedad("custom.cellOptions", {"type": "color-text"}),
                    propiedad("color", {"mode": "thresholds"}),
                ],
            )
        ],
    }
    return panel


def ultima_muestra() -> list:
    nota = (
        "Edad de la muestra, no del evento. "
        f"Por debajo de {FRESCURA} s se lee el número. "
        "«atrasada» nombra la fuente que superó ese plazo: Colector, Sondas o Ruta de PE1."
    )
    # Debajo del mapa: las tarjetas de arriba ocupan y=0..3; el mapa empieza en y=4.
    fila = 4 + mapa_flujo.ALTO
    consultas = (
        (51, "Colector", 0, "(time() - l3vpn_collector_muestra_timestamp_seconds)"),
        (52, "Sondas", 8, "(time() - max(l3vpn_servicio_muestra_timestamp_seconds))"),
        (53, "Ruta de PE1", 16, "(time() - l3vpn_camino_muestra_timestamp_seconds)"),
    )
    paneles = []
    for ident, titulo, x, expr in consultas:
        panel = stat(
            ident,
            "",
            x,
            fila,
            8,
            1,
            nota,
            [objetivo("A", expr, titulo, True)],
            [
                por_ref(
                    "A",
                    [
                        propiedad("unit", f"suffix:s · {titulo}"),
                        propiedad("decimals", 0),
                        propiedad(
                            "mappings",
                            [
                                {
                                    "type": "range",
                                    "options": {
                                        "from": FRESCURA,
                                        "to": 1000000000,
                                        "result": {
                                            "text": f"atrasada · {titulo}",
                                            "color": FALLO,
                                            "index": 0,
                                        },
                                    },
                                }
                            ],
                        ),
                    ],
                )
            ],
            solo_valor=True,
        )
        panel["options"]["colorMode"] = "value"
        panel["options"]["textMode"] = "value"
        panel["options"]["text"] = {"titleSize": 1, "valueSize": 14}
        panel["options"]["justifyMode"] = "center"
        panel["transparent"] = True
        panel["fieldConfig"]["defaults"]["thresholds"] = {
            "mode": "absolute",
            "steps": [
                {"color": OK, "value": None},
                {"color": FALLO, "value": FRESCURA},
            ],
        }
        paneles.append(panel)
    return paneles


def tablero() -> dict:
    nota_ospf = (
        f"Operativas sobre {OSPF_VISTAS}. Cada adyacencia se cuenta una vez por extremo: "
        "PE1 ve a P1 y P2, PE2 ve a P1 y P2, P1 ve a PE1, PE2 y P2, P2 ve a PE1, PE2 y P1. "
        "«A revisar» suma las que no están en Full, las ausentes y las sin datos. "
        "Un vecino que deja de aparecer no reduce el denominador. Un clic abre el detalle de OSPF."
    )
    nota_ldp = (
        f"Operativas sobre {LDP_VISTAS}, una sesión LDP por extremo. "
        "No es el estado del cable: eso está en el mapa, con el OSPF de los dos extremos. "
        "Un clic abre el detalle de LDP."
    )
    nota_vpn = (
        "Operativa sobre 1. La sesión MP-BGP VPNv4 se lee solo en PE1, hacia PE2. "
        "No se duplica en PE2. Un clic abre esa fila."
    )
    nota_ebgp = (
        "Operativas sobre 4, leídas en el PE y no en el CE: "
        "sucursal y centro de A (CUST) y de B (CUST_B). Un clic abre el detalle de eBGP."
    )
    return envoltura(
        "l3vpn-operacion",
        "Operación de la L3VPN empresarial",
        (
            "Primera pantalla: salud de las dos empresas, camino de PE1 a PE2 y el núcleo. "
            "La cronología queda debajo del mapa. Duraciones, enlaces y caudal están en el detalle. "
            f"Muestreo cada 15 s. Una muestra con más de {FRESCURA} s se lee como Sin datos."
        ),
        [
            tarjeta_empresa(2, "Sucursal A", "A", 0, compacto=True),
            tarjeta_empresa(3, "Sucursal B", "B", 4, compacto=True),
            camino_activo(compacto=True),
            plano(5, "OSPF", 12, "l3vpn_ospf_vecino", OSPF_VISTAS, "OSPF", nota_ospf, compacto=True),
            plano(14, "LDP", 15, "l3vpn_ldp_sesion", LDP_VISTAS, "LDP", nota_ldp, compacto=True),
            plano(15, "VPNv4", 18, "l3vpn_vpnv4_sesion", VPN_SESIONES, "VPNv4", nota_vpn, compacto=True),
            plano(16, "eBGP", 21, "l3vpn_ebgp_sesion", EBGP_SESIONES, "eBGP", nota_ebgp, compacto=True),
            mapa_flujo.panel(DS, FRESCURA),
            *ultima_muestra(),
            cronologia(),
        ],
        [
            enlace_dashboard("Detalle de protocolos", "/d/l3vpn-detalle"),
            enlace_dashboard("Recursos de la VM", "/d/l3vpn-recursos"),
        ],
        anotaciones=[
            anotacion(
                "Cambio de camino",
                "changes((max without (siguiente_salto, interfaz, extremo) (l3vpn_camino_estado))[45s:15s]) > 0",
                PRINCIPAL,
            ),
            anotacion(
                "Cambio de BFD P1–P2",
                'changes((l3vpn_bfd_estado{peer="10.0.24.1",interfaz="ether4"})[45s:15s]) > 0',
                FALLO,
            ),
            anotacion(
                "Cambio de servicio",
                "changes((l3vpn_servicio_estado)[45s:15s]) > 0",
                VERDE_A,
            ),
        ],
    )


def variable(
    nombre: str,
    etiqueta: str,
    consulta: str,
    valores: list | None = None,
    *,
    todos: bool = True,
) -> dict:
    if valores is None:
        valores = [(item, item) for item in consulta.split(",")]
    opciones = []
    if todos:
        opciones.append({"selected": True, "text": "Todos", "value": "$__all"})
    for indice, (texto, valor) in enumerate(valores):
        opciones.append({"selected": not todos and indice == 0, "text": texto, "value": valor})
    consulta = ",".join(valor for _texto, valor in valores)
    actual = opciones[0]
    return {
        "name": nombre,
        "label": etiqueta,
        "type": "custom",
        "query": consulta,
        "options": opciones,
        "current": {"selected": True, "text": actual["text"], "value": actual["value"]},
        "includeAll": todos,
        "allValue": ".*" if todos else None,
        "multi": False,
        "hide": 0,
        "skipUrlSync": False,
    }


def filtro_sesion(metrica: str) -> str:
    return (
        f'{metrica}{{protocolo=~"$protocolo",router=~"$router",vrf=~"$vrf"}}\n'
        "and ignoring (protocolo, router, vecino, interfaz, vrf, estado, as_remoto, atencion, inventario, clave)\n"
        f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})"
    )


INVENTARIO_FILTRADO = 'l3vpn_sesion_estado{protocolo=~"$protocolo",router=~"$router",vrf=~"$vrf",inventario="si"}'


def observaciones() -> str:
    """Observaciones distintas del filtro en el intervalo, por la etiqueta estable clave."""
    return f"count(count by (clave) (last_over_time({INVENTARIO_FILTRADO}[$__range])))"


def media_por_sesion(condicion: str) -> str:
    """Segundos medios por observación en los que se cumple la condición.

    Cada punto de la cuadrícula de 15 s cuenta una vez cada clave que cumple
    la condición con una lectura fresca. Una clave cuyo estado nativo cambia
    sigue siendo la misma observación.
    """
    fresca = f"on() {edad('l3vpn_detalle_muestra_timestamp_seconds')}"
    por_paso = f"count(count by (clave) (({condicion}) and {fresca}))"
    return f"((sum_over_time(({por_paso})[$__range:15s]) or vector(0)) * 15) / {observaciones()}"


def tiempo_medio() -> dict:
    sesion = INVENTARIO_FILTRADO
    operativo = media_por_sesion(f"{sesion} == 1")
    revisar = media_por_sesion(f"({sesion} == 0) or ({sesion} == 2)")
    panel = duracion(
        3,
        "Tiempo medio por sesión en el intervalo",
        0,
        24,
        "Promedio por observación del filtro, en tiempo de reloj: las tres duraciones suman la ventana. "
        "Con todo sano durante 15 min se lee Operativo 00:15:00, sea una sesión o treinta y una. "
        "Cada punto de una cuadrícula común de 15 s suma 15 s al estado de cada observación. "
        "Operativo es el valor 1. A revisar son los valores 0 (no operativa) y 2 (vecino ausente). "
        f"Sin datos es el valor 3, una lectura con más de {FRESCURA} s o un hueco. "
        "Observaciones cuenta las claves distintas que aparecieron en el intervalo: "
        "un vecino que cae y vuelve sigue siendo una observación.",
        [
            objetivo("A", operativo, "Operativo", True),
            objetivo("B", revisar, "A revisar", True),
            objetivo("C", f"clamp_min($__range_s - ({operativo}) - ({revisar}), 0)", "Sin datos", True),
            objetivo("D", observaciones(), "Observaciones", True),
        ],
    )
    panel["fieldConfig"]["defaults"]["noValue"] = "Sin datos"
    panel["fieldConfig"]["overrides"] = [por_ref("D", [propiedad("unit", "none"), propiedad("decimals", 0)])]
    panel["gridPos"] = {"h": 4, "w": 24, "x": 0, "y": 0}
    return panel


COLUMNAS_SESION = [
    "Protocolo",
    "Router",
    "Vecino",
    "Estado nativo",
    "Tiempo nativo",
    "Atención",
    "VRF",
    "Interfaz o VRF",
    "Observado al menos desde",
    "AS remoto",
    "Prefijos",
]


def tablero_detalle() -> dict:
    tabla_panel = base(
        2,
        "table",
        "Vecinos y sesiones",
        0,
        4,
        24,
        14,
        "Una fila por observación. OSPF, LDP y BFD se listan desde los dos extremos. "
        "VPNv4 solo desde PE1. eBGP desde el PE, con el AS remoto y los prefijos recibidos. "
        "«Vecino ausente» es una consulta completa que ya no lista ese vecino. "
        "«Sin datos» es una consulta fallida o una muestra vencida. "
        "Cada fila de OSPF, LDP y BFD es la vista local de un extremo, no una sesión única. "
        "VPNv4 es una sesión, leída solo en PE1. eBGP es una sesión por acceso, leída en el PE. "
        "«Tiempo nativo» es el temporizador de RouterOS. LDP no lo publica y la celda dice Sin dato. "
        "«Observado al menos desde» es el reloj de este proceso mientras la evidencia no se interrumpe. "
        "Un reinicio del colector vuelve a empezar ese reloj. "
        "Debajo están las duraciones del intervalo, los cinco enlaces, la ruta y el caudal.",
    )
    tabla_panel["targets"] = [
        {**objetivo("A", filtro_sesion("l3vpn_sesion_estado"), "", True), "format": "table", "instant": True},
        {
            **objetivo(
                "B",
                'l3vpn_sesion_segundos{protocolo=~"$protocolo",router=~"$router",vrf=~"$vrf"}\n'
                "and ignoring (protocolo, router, vrf, clave)\n"
                f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})",
                "",
                True,
            ),
            "format": "table",
            "instant": True,
        },
        {
            **objetivo(
                "C",
                '(l3vpn_sesion_observado_desde_seconds{protocolo=~"$protocolo",router=~"$router",vrf=~"$vrf"} * 1000)\n'
                "and ignoring (protocolo, router, vrf, clave)\n"
                f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})",
                "",
                True,
            ),
            "format": "table",
            "instant": True,
        },
        {
            **objetivo(
                "D",
                'l3vpn_sesion_prefijos{protocolo=~"$protocolo",router=~"$router",vrf=~"$vrf"}\n'
                "and ignoring (protocolo, router, vrf, clave)\n"
                f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})",
                "",
                True,
            ),
            "format": "table",
            "instant": True,
        },
    ]
    tabla_panel["options"] = {
        "showHeader": True,
        "sortBy": [{"displayName": "Atención", "desc": True}],
        "footer": {"show": False, "reducer": ["count"], "countRows": True},
        "cellHeight": "sm",
    }
    tabla_panel["transformations"] = [
        {"id": "labelsToFields", "options": {"mode": "columns"}},
        {"id": "joinByField", "options": {"byField": "clave", "mode": "outer"}},
        {
            "id": "organize",
            "options": {
                "excludeByName": {
                    "Time": True,
                    "Time 1": True,
                    "Time 2": True,
                    "Time 3": True,
                    "__name__": True,
                    "job": True,
                    "instance": True,
                    "clave": True,
                    "inventario": True,
                    "protocolo 2": True,
                    "protocolo 3": True,
                    "router 2": True,
                    "router 3": True,
                    "vrf 2": True,
                    "vrf 3": True,
                    "Value": True,
                    "Value #A": True,
                },
                "renameByName": {
                    "protocolo": "Protocolo",
                    "protocolo 1": "Protocolo",
                    "router": "Router",
                    "router 1": "Router",
                    "vecino": "Vecino",
                    "interfaz": "Interfaz o VRF",
                    "vrf": "VRF",
                    "vrf 1": "VRF",
                    "estado": "Estado nativo",
                    "as_remoto": "AS remoto",
                    "atencion": "Atención",
                    "Value #B": "Tiempo nativo",
                    "Value #C": "Observado al menos desde",
                    "Value #D": "Prefijos",
                    "Value 1": "Tiempo nativo",
                    "Value 2": "Observado al menos desde",
                    "Value 3": "Prefijos",
                },
            },
        },
        {"id": "filterFieldsByName", "options": {"include": {"names": COLUMNAS_SESION}}},
        # Tras unir y renombrar, los nombres de entrada ya son los visibles.
        {
            "id": "organize",
            "options": {
                "excludeByName": {},
                "renameByName": {},
                "indexByName": {nombre: indice for indice, nombre in enumerate(COLUMNAS_SESION)},
            },
        },
    ]
    tabla_panel["fieldConfig"] = {
        "defaults": {"noValue": "—", "custom": {"align": "auto", "filterable": True, "inspect": False}},
        "overrides": [
            por_nombre(
                "Estado nativo",
                [
                    propiedad(
                        "mappings",
                        [
                            {"type": "value", "options": {"ausente": {"text": "Vecino ausente", "color": FALLO}}},
                            {"type": "value", "options": {"sin datos": {"text": "Sin datos", "color": NEUTRO}}},
                            {"type": "value", "options": {"Full": {"text": "Full", "color": OK}}},
                            {"type": "value", "options": {"OPERATIONAL": {"text": "OPERATIONAL", "color": OK}}},
                            {"type": "value", "options": {"Established": {"text": "Established", "color": OK}}},
                            {"type": "value", "options": {"up": {"text": "up", "color": OK}}},
                        ],
                    ),
                    propiedad("custom.cellOptions", {"type": "color-text"}),
                ],
            ),
            por_nombre(
                "Atención",
                [
                    propiedad(
                        "mappings",
                        [
                            {"type": "value", "options": {"si": {"text": "revisar", "color": FALLO}}},
                            {"type": "value", "options": {"no": {"text": "en orden", "color": OK}}},
                        ],
                    ),
                    propiedad("custom.cellOptions", {"type": "color-text"}),
                ],
            ),
            por_nombre(
                "Tiempo nativo",
                [propiedad("unit", "s"), propiedad("decimals", 0), propiedad("noValue", "Sin dato")],
            ),
            por_nombre(
                "Observado al menos desde",
                [propiedad("unit", "dateTimeFromNow"), propiedad("noValue", "Sin dato")],
            ),
            por_nombre("Prefijos", [propiedad("decimals", 0)]),
        ],
    }
    tabla_panel["gridPos"]["h"] = 10
    tabla_panel["gridPos"]["y"] = 19
    duraciones = tiempos()
    for panel_duracion in duraciones:
        panel_duracion["gridPos"]["y"] = 29
        panel_duracion["gridPos"]["h"] = 4
    enlaces = mapa_nucleo()
    for panel_enlace in enlaces:
        panel_enlace["gridPos"]["y"] = 33
    ruta = rutas_vrf()
    ruta["gridPos"]["y"] = 10
    ruta["gridPos"]["h"] = 5
    latencia = latencia_panel()
    latencia["gridPos"]["y"] = 4
    latencia["gridPos"]["h"] = 6
    caudales = caudal_ahora()
    for panel_caudal in caudales:
        panel_caudal["gridPos"]["y"] = 37
    trafico = trafico_panel()
    trafico["gridPos"]["y"] = 41
    sesiones = tiempo_medio()
    sesiones["gridPos"]["y"] = 15
    return envoltura(
        "l3vpn-detalle",
        "Detalle de protocolos",
        "Arriba, la empresa elegida: sonda HTTP, latencia, duración por estado y la ruta de su VRF. "
        "Debajo, el filtro por protocolo, router y VRF. "
        "OSPF, LDP y BFD son la vista local de cada extremo. VPNv4 es una sesión leída en PE1. "
        "eBGP es una sesión por acceso, leída en el PE. "
        "La sesión LDP no es el estado físico del enlace.",
        [
            sonda_empresa(),
            duracion_empresa(),
            latencia,
            ruta,
            sesiones,
            tabla_panel,
            *duraciones,
            *enlaces,
            *caudales,
            trafico,
        ],
        [
            enlace_dashboard("Volver a Operación", "/d/l3vpn-operacion"),
            enlace_dashboard("Recursos de la VM", "/d/l3vpn-recursos"),
        ],
        [
            variable("empresa", "Empresa", "A,B"),
            variable("protocolo", "Protocolo", "OSPF,LDP,VPNv4,eBGP,BFD"),
            variable("router", "Router", "PE1,PE2,P1,P2"),
            variable(
                "vrf",
                "VRF",
                "",
                [
                    ("núcleo", "núcleo"),
                    ("vpn", "vpn"),
                    ("CUST · empresa A", "CUST · empresa A"),
                    ("CUST_B · empresa B", "CUST_B · empresa B"),
                ],
            ),
        ],
    )


def tablero_enlace() -> dict:
    """Vista de un enlace del núcleo abierta desde el mapa."""
    nota = (
        "Interfaces, estado OSPF de los dos extremos e histórico RX/TX del extremo medido. "
        "El mapa abre esta vista con el enlace elegido; el rango y la zona horaria se copian de la portada."
    )
    estado = (
        'l3vpn_enlace_estado{enlace=~"$enlace"}\n'
        "and ignoring (enlace, papel, trafico)\n"
        f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})"
    )
    activo = (
        'l3vpn_enlace_en_camino{enlace=~"$enlace"}\n'
        "and ignoring (enlace, origen)\n"
        f"((time() - l3vpn_camino_muestra_timestamp_seconds) < {FRESCURA})"
    )
    resumen = stat(
        2,
        "Estado del enlace",
        0,
        0,
        8,
        5,
        nota,
        [
            objetivo("A", estado, "Enlace", True),
            objetivo("B", activo, "{{origen}}", True),
            objetivo(
                "C",
                (
                    '(\n'
                    '  (sum(rate(l3vpn_enlace_bytes_total{enlace=~"$enlace",sentido="rx"}[1m])) * 8)\n'
                    "  or\n"
                    '  ((l3vpn_enlace_medicion{enlace=~"$enlace"} == 0) * -1)\n'
                    ")\n"
                    "and on()\n"
                    f"(((time() - l3vpn_collector_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)"
                ),
                "RX",
                True,
            ),
            objetivo(
                "D",
                (
                    '(\n'
                    '  (sum(rate(l3vpn_enlace_bytes_total{enlace=~"$enlace",sentido="tx"}[1m])) * 8)\n'
                    "  or\n"
                    '  ((l3vpn_enlace_medicion{enlace=~"$enlace"} == 0) * -1)\n'
                    ")\n"
                    "and on()\n"
                    f"(((time() - l3vpn_collector_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)"
                ),
                "TX",
                True,
            ),
        ],
        [
            por_ref("A", [propiedad("mappings", ESTADO_ENLACE), propiedad("decimals", 0)]),
            por_ref("B", [propiedad("mappings", EN_CAMINO), propiedad("decimals", 0)]),
            por_ref("C", _caudal_campos()),
            por_ref("D", _caudal_campos()),
        ],
    )
    resumen["options"]["colorMode"] = "value"
    resumen["options"]["text"] = {"titleSize": 12, "valueSize": 18}

    extremos = {
        "PE1 — P1": (("PE1", "ether3"), ("P1", "ether2")),
        "P1 — P2": (("P1", "ether4"), ("P2", "ether2")),
        "P2 — PE2": (("P2", "ether3"), ("PE2", "ether4")),
        "PE1 — P2": (("PE1", "ether4"), ("P2", "ether4")),
        "P1 — PE2": (("P1", "ether3"), ("PE2", "ether2")),
    }
    # Una sola consulta; la tabla filtra por el enlace elegido vía label join.
    ospf = (
        'l3vpn_ospf_vecino{inventario="si"}\n'
        "and on()\n"
        f"((time() - l3vpn_detalle_muestra_timestamp_seconds) < {FRESCURA})"
    )
    tabla_ospf = base(
        3,
        "table",
        "Extremos OSPF",
        8,
        0,
        16,
        5,
        "Cada fila es la vista local de un extremo. «disponible» en la tarjeta exige Full en los dos.",
    )
    tabla_ospf["targets"] = [{**objetivo("A", ospf, "", True), "format": "table", "instant": True}]
    tabla_ospf["options"] = {
        "showHeader": True,
        "sortBy": [{"displayName": "Router", "desc": False}],
        "footer": {"show": False},
        "cellHeight": "sm",
    }
    # Filtra a los extremos del enlace seleccionado con una transformación: no hay
    # variable de interfaz. Se listan todos y el título aclara el mapeo.
    tabla_ospf["transformations"] = [
        {"id": "labelsToFields", "options": {"mode": "columns"}},
        {
            "id": "filterByValue",
            "options": {
                "filters": [
                    {
                        "fieldName": "router",
                        "config": {
                            "id": "regex",
                            "options": {"value": "^(PE1|PE2|P1|P2)$"},
                        },
                    }
                ],
                "type": "include",
                "match": "any",
            },
        },
        {
            "id": "organize",
            "options": {
                "excludeByName": {
                    "Time": True,
                    "Value": True,
                    "__name__": True,
                    "job": True,
                    "instance": True,
                    "inventario": True,
                },
                "renameByName": {
                    "router": "Router",
                    "vecino": "Vecino",
                    "interfaz": "Interfaz",
                    "estado": "Estado",
                },
                "indexByName": {"router": 0, "interfaz": 1, "vecino": 2, "estado": 3},
            },
        },
    ]
    tabla_ospf["fieldConfig"] = {
        "defaults": {"noValue": "Sin datos", "custom": {"align": "auto", "filterable": True}},
        "overrides": [
            por_nombre(
                "Estado",
                [
                    propiedad("mappings", ESTADO_TEXTO),
                    propiedad("custom.cellOptions", {"type": "color-text"}),
                ],
            )
        ],
    }
    # Nota con el mapa de extremos del enlace activo, para orientarse en la tabla.
    mapa = " · ".join(
        f"{nombre}: {a[0]} {a[1]} ↔ {b[0]} {b[1]}" for nombre, (a, b) in extremos.items()
    )
    tabla_ospf["description"] += f" Extremos por enlace: {mapa}."

    historico = serie(
        4,
        "RX / TX del extremo medido",
        5,
        10,
        "Bit/s del contador de un solo extremo. No se suma el otro. "
        "Sin medición: esa interfaz no publicó contador.",
        [
            objetivo(
                "A",
                (
                    'sum by (sentido, extremo, interfaz) (\n'
                    '  rate(l3vpn_enlace_bytes_total{enlace=~"$enlace"}[1m])\n'
                    ") * 8\n"
                    "* on() group_left()\n"
                    f"(((time() - l3vpn_collector_muestra_timestamp_seconds) < bool {FRESCURA}) == 1)"
                ),
                "{{sentido}} · {{extremo}} {{interfaz}}",
                False,
            )
        ],
        [
            por_nombre(nombre, [propiedad("color", {"mode": "fixed", "fixedColor": color})])
            for nombre, color in (
                ("rx · PE1 ether3", PRINCIPAL),
                ("tx · PE1 ether3", "#4fc3f7"),
                ("rx · P1 ether4", PRINCIPAL),
                ("tx · P1 ether4", "#4fc3f7"),
                ("rx · P2 ether3", PRINCIPAL),
                ("tx · P2 ether3", "#4fc3f7"),
                ("rx · PE1 ether4", RESPALDO),
                ("tx · PE1 ether4", "#ce93d8"),
                ("rx · P1 ether3", AVISO),
                ("tx · P1 ether3", "#ffe082"),
            )
        ],
        "bps",
        1,
    )
    historico["options"]["legend"] = {
        "displayMode": "table",
        "placement": "right",
        "showLegend": True,
        "calcs": ["lastNotNull", "max"],
    }
    return envoltura(
        "l3vpn-enlace",
        "Detalle del enlace",
        "Interfaces, estado e histórico RX/TX de un enlace del núcleo. "
        "Se abre desde el mapa con el rango y la zona horaria de la portada.",
        [resumen, tabla_ospf, historico],
        [
            enlace_dashboard("Volver a Operación", "/d/l3vpn-operacion"),
            enlace_dashboard("Detalle de protocolos", "/d/l3vpn-detalle"),
        ],
        [
            variable(
                "enlace",
                "Enlace",
                "",
                [(nombre, nombre) for nombre in INTERFACES],
                todos=False,
            )
        ],
    )


def serie_recurso(ident, titulo, y, consulta, unidad, nota) -> dict:
    panel = serie(
        ident,
        titulo,
        y,
        8,
        nota,
        [objetivo("A", consulta, "{{grupo}} · {{papel}}", False)],
        [],
        unidad,
        1,
        120000,
    )
    panel["gridPos"]["w"] = 24
    panel["options"]["legend"] = {
        "displayMode": "table",
        "placement": "right",
        "showLegend": True,
        "calcs": ["lastNotNull", "max"],
        "sortBy": "Last *",
        "sortDesc": True,
    }
    panel["options"]["tooltip"] = {"mode": "multi", "sort": "desc"}
    panel["fieldConfig"]["defaults"]["custom"]["fillOpacity"] = 0
    return panel


def tablero_recursos() -> dict:
    fresco = f"((time() - l3vpn_recursos_muestra_timestamp_seconds) < {FRESCURA_RECURSOS})"
    cpu = stat(
        1,
        "CPU de la VM",
        0,
        0,
        8,
        4,
        "Porcentaje de todos los núcleos de la máquina virtual. "
        "100 % significa que el total de vCPU está ocupado, no un solo núcleo. "
        "El filtro «Grupo» no cambia esta tarjeta. "
        "Sale de /proc/stat del invitado. El tiempo de espera de disco cuenta como ocupado. "
        f"La pasada es de 45 s y una muestra con más de {FRESCURA_RECURSOS} s se muestra como Sin datos.",
        [objetivo("A", f"l3vpn_vm_cpu_porcentaje and {fresco}", "todos los núcleos", True)],
        [],
    )
    cpu["fieldConfig"]["defaults"]["unit"] = "percent"
    cpu["fieldConfig"]["defaults"]["decimals"] = 1
    cpu["fieldConfig"]["defaults"]["max"] = 100
    memoria = stat(
        2,
        "Memoria de la VM",
        8,
        0,
        8,
        4,
        "MemTotal menos MemAvailable, en MiB. El segundo valor es el total de la VM. "
        "No se reescala a GiB.",
        [
            objetivo("A", f"l3vpn_vm_memoria_mib and {fresco}", "MiB en uso", True),
            objetivo("B", f"l3vpn_vm_memoria_total_mib and {fresco}", "MiB total", True),
        ],
        [],
    )
    memoria["fieldConfig"]["defaults"]["unit"] = "none"
    memoria["fieldConfig"]["defaults"]["decimals"] = 0
    nota = base(
        3,
        "text",
        "Cómo se lee",
        16,
        0,
        8,
        4,
        "",
    )
    nota["options"] = {
        "mode": "markdown",
        "content": (
            "**Contenedor:** 100 % de CPU = 1 núcleo, como `docker stats`.  \n"
            "**VM:** 100 % = el total de vCPU. La RAM es la del invitado completo: incluye el laboratorio FRR si sigue encendido.  \n"
            "RAM en MiB. Muestreo cada 45 s. CHR corre en TCG porque esta VM no tiene /dev/kvm."
        ),
    }
    return envoltura(
        "l3vpn-recursos",
        "Recursos de la VM",
        "CPU y memoria del invitado y de los contenedores del laboratorio. No incluye temperaturas.",
        [
            cpu,
            memoria,
            nota,
            serie_recurso(
                4,
                "CPU por contenedor",
                4,
                f'l3vpn_contenedor_cpu_porcentaje{{grupo=~"$grupo"}} and ignoring (contenedor, grupo, papel) {fresco}',
                "percent",
                "100 % es un núcleo, como docker stats. El filtro «Grupo» elige router, aplicacion o monitoreo.",
            ),
            serie_recurso(
                5,
                "Memoria por contenedor, MiB",
                12,
                f'l3vpn_contenedor_memoria_mib{{grupo=~"$grupo"}} and ignoring (contenedor, grupo, papel) {fresco}',
                "none",
                "MiB por contenedor, sin reescalar. No es la memoria de la VM. El filtro «Grupo» se aplica aquí.",
            ),
        ],
        [
            enlace_dashboard("Volver a Operación", "/d/l3vpn-operacion"),
            enlace_dashboard("Detalle de protocolos", "/d/l3vpn-detalle"),
        ],
        [variable("grupo", "Grupo", "router,aplicacion,monitoreo")],
        refresco="30s",
    )


def main() -> None:
    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    salidas = {
        DESTINO: tablero(),
        DESTINO.with_name("detalle-l3vpn.json"): tablero_detalle(),
        DESTINO.with_name("detalle-enlace.json"): tablero_enlace(),
        DESTINO.with_name("recursos-l3vpn.json"): tablero_recursos(),
    }
    for ruta, documento in salidas.items():
        if documento["uid"] not in {
            "l3vpn-operacion",
            "l3vpn-detalle",
            "l3vpn-enlace",
            "l3vpn-recursos",
        }:
            raise SystemExit(ruta.name)
        texto = json.dumps(documento, ensure_ascii=False, indent=2) + "\n"
        ruta.write_text(texto, encoding="utf-8")
        if json.loads(texto) != documento:
            raise SystemExit(ruta.name)
        print(ruta)


if __name__ == "__main__":
    main()

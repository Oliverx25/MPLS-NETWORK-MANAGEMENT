"""Interfaz Dash. Los callbacks solo leen la última instantánea del sondeo."""

from __future__ import annotations

import logging
from pathlib import Path

import dash_cytoscape as cito
from dash import Dash, Input, Output, ctx, dcc, html, no_update

from config import cargar_configuracion
from database import BaseDatos
from incident_manager import GestorIncidentes, formato_duracion
from inventory import Inventario, cargar_inventario
from notifier import crear_notificador
from poller import Sondeador
from snmp_manager import GestorSnmp
from topology import MARCA, Anotaciones, cargar_anotaciones, construir_elementos, construir_hoja

CARPETA = Path(__file__).resolve().parent
REGISTRO = logging.getLogger("nms")

ADMIN = {1: "up", 2: "down", 3: "testing"}
OPER = {
    1: "up",
    2: "down",
    3: "testing",
    4: "unknown",
    5: "dormant",
    6: "notPresent",
    7: "lowerLayerDown",
}
ALCANCE = {
    "ambos_extremos": "los dos extremos SNMP",
    "un_extremo": "un extremo SNMP; el otro no tiene agente",
    "sin_snmp": "sin agente en los extremos",
}


def _tasa(bps: float | None, discontinuidad: bool) -> str:
    if discontinuidad:
        return "discontinuidad"
    if bps is None:
        return "sin dato"
    if bps < 1000:
        return f"{bps:.0f} bps"
    if bps < 1_000_000:
        return f"{bps / 1000:.1f} kbps"
    return f"{bps / 1_000_000:.2f} Mbps"


def _bytes(valor: int | None) -> str:
    if valor is None:
        return "—"
    return f"{valor:,}".replace(",", " ")


def _uptime(ticks: int | None) -> str:
    if ticks is None:
        return "—"
    segundos = int(ticks) // 100
    dias, resto = divmod(segundos, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, seg = divmod(resto, 60)
    if dias:
        return f"{dias}d {horas}h {minutos}m"
    return f"{horas}h {minutos}m {seg}s"


def _aviso(fila: dict, fase: str) -> str:
    if fase == "recuperacion" and fila.get("estado") == "abierto":
        return "—"
    clave = "deteccion" if fase == "deteccion" else "recuperacion"
    clasificacion = fila.get(f"notificacion_{clave}") or "pendiente"
    sid = fila.get(f"sid_{clave}")
    solicitud = fila.get(f"estado_solicitud_{clave}")
    if fila.get(f"entregado_{clave}"):
        return f"entregada {sid or ''}".strip()
    if clasificacion == "modo_prueba":
        return "modo prueba, no enviado"
    if clasificacion == "sin_credenciales":
        return "sin credenciales"
    if clasificacion == "fallo":
        return "fallo de envío"
    if clasificacion == "solicitado":
        return "solicitado, no entregado"
    if sid:
        return f"solicitud {solicitud or 'aceptada'} · {sid}"
    return clasificacion


def _chip(titulo: str, valor, clase: str = ""):
    return html.Div(
        className=f"chip {clase}".strip(),
        children=[html.Span(titulo, className="chip-titulo"), html.Strong(str(valor), className="chip-valor")],
    )


def _leyenda():
    items = [
        ("operativo", "operativo · línea continua"),
        ("caido", "caído · línea discontinua"),
        ("admin", "admin · línea discontinua, más gruesa"),
        ("degradado", "degradado · línea punteada"),
        ("desconocido", "desconocido / inalcanzable · línea punteada gris"),
    ]
    return html.Ul(
        className="leyenda",
        children=[html.Li(className=f"leyenda-{clase}", children=texto) for clase, texto in items],
    )


def _resumen(inventario: Inventario, sondeador: Sondeador, abiertos: int):
    foto = sondeador.instantanea()
    snmp = inventario.nodos_snmp()
    disponibles = sum(1 for nodo in snmp if foto.nodos.get(nodo.nombre) and foto.nodos[nodo.nombre].alcanzable)
    activos = sum(1 for enlace in foto.enlaces.values() if enlace.estado == "UP")
    afectados = sum(
        1
        for enlace in foto.enlaces.values()
        if enlace.vigilado and enlace.estado in {"DOWN", "ADMIN_DOWN", "DEGRADED", "UNREACHABLE"}
    )
    return html.Div(
        className="chips",
        children=[
            _chip("Laboratorio", inventario.nombre),
            _chip("Estado", foto.general, f"estado-{foto.general.replace(' ', '-')}"),
            _chip("Administrables", len(snmp)),
            _chip("Disponibles", disponibles),
            _chip("Enlaces activos", activos),
            _chip("Enlaces afectados", afectados),
            _chip("Incidentes abiertos", abiertos),
            _chip("Última actualización", foto.marca_tiempo or "aún no hay sondeo"),
        ],
    )


def _tabla_interfaces(muestra) -> html.Table:
    filas = []
    for nombre in sorted(muestra.interfaces):
        iface = muestra.interfaces[nombre]
        filas.append(
            html.Tr(
                children=[
                    html.Td(nombre),
                    html.Td(MARCA.get(iface.estado, iface.estado)),
                    html.Td(ADMIN.get(iface.admin, "—")),
                    html.Td(OPER.get(iface.oper, "—")),
                    html.Td(_bytes(iface.octetos_rx)),
                    html.Td(_bytes(iface.octetos_tx)),
                    html.Td(_tasa(iface.tasa_rx_bps, iface.discontinuidad)),
                    html.Td(_tasa(iface.tasa_tx_bps, iface.discontinuidad)),
                    html.Td(iface.errores_rx if iface.errores_rx is not None else "—"),
                    html.Td(iface.errores_tx if iface.errores_tx is not None else "—"),
                    html.Td("32 bits" if iface.ancho_contador == 32 else "64 bits"),
                ]
            )
        )
    return html.Table(
        className="tabla",
        children=[
            html.Thead(
                html.Tr(
                    [
                        html.Th(titulo)
                        for titulo in (
                            "Interfaz",
                            "Estado",
                            "Admin",
                            "Oper",
                            "Bytes rx",
                            "Bytes tx",
                            "Tasa rx",
                            "Tasa tx",
                            "Errores rx",
                            "Errores tx",
                            "Contador",
                        )
                    ]
                )
            ),
            html.Tbody(filas),
        ],
    )


def _incidentes_html(filas: list[dict]) -> html.Table:
    cuerpo = []
    for fila in filas:
        cuerpo.append(
            html.Tr(
                className=f"sev-{fila['severidad']} est-{fila['estado']}",
                children=[
                    html.Td(fila["id"]),
                    html.Td(fila["estado"]),
                    html.Td(fila["severidad"]),
                    html.Td(fila["tipo"]),
                    html.Td(fila.get("dispositivo") or "—"),
                    html.Td(fila.get("enlace") or fila.get("interfaz") or "—"),
                    html.Td(MARCA.get(fila.get("estado_observado"), fila.get("estado_observado"))),
                    html.Td(fila.get("inicio")),
                    html.Td(fila.get("recuperacion") or "—"),
                    html.Td(formato_duracion(fila.get("duracion_segundos"))),
                    html.Td(f"detección: {_aviso(fila, 'deteccion')} · recuperación: {_aviso(fila, 'recuperacion')}"),
                ],
            )
        )
    if not cuerpo:
        cuerpo.append(html.Tr([html.Td("Sin incidentes para este filtro", colSpan=11)]))
    return html.Table(
        className="tabla",
        children=[
            html.Thead(
                html.Tr(
                    [
                        html.Th(titulo)
                        for titulo in (
                            "Id",
                            "Estado",
                            "Severidad",
                            "Tipo",
                            "Dispositivo",
                            "Enlace",
                            "Observado",
                            "Inicio",
                            "Recuperación",
                            "Duración",
                            "WhatsApp",
                        )
                    ]
                )
            ),
            html.Tbody(cuerpo),
        ],
    )


def _panel_nodo(inventario: Inventario, sondeador: Sondeador, incidentes: GestorIncidentes, seleccionado: str | None):
    if not seleccionado or seleccionado not in inventario.nodos:
        if seleccionado:
            return html.P("Grupo de la topología. Elige un nodo o un enlace.")
        return html.P("Selecciona un router o un enlace.")
    nodo = inventario.nodos[seleccionado]
    foto = sondeador.instantanea()
    muestra = foto.nodos.get(nodo.nombre)
    if nodo.desplegado is None:
        despliegue = "despliegue no contrastado"
    elif nodo.desplegado:
        despliegue = "desplegado"
    else:
        despliegue = "declarado, no aparece en topology-data.json"
    piezas = [
        html.H3(nodo.nombre),
        html.P(f"Rol {nodo.rol} · empresa {nodo.empresa or '—'} · sede {nodo.sede or '—'}"),
        html.P(f"Gestión {nodo.direccion_gestion or '—'} · {nodo.kind} · {nodo.imagen or 'sin imagen'}"),
        html.P(despliegue),
    ]
    if not nodo.admite_snmp:
        piezas.append(html.P("Sin agente SNMP. No se inventa el estado de sus interfaces."))
    elif muestra is None:
        piezas.append(html.P("SNMP aún no consultado."))
    elif not muestra.alcanzable:
        piezas.append(html.P(f"SNMP inalcanzable. {muestra.error or ''} Las interfaces no se marcan caídas."))
    else:
        piezas.extend(
            [
                html.P(
                    f"SNMP operativo · sysName {muestra.sys_name or '—'} · uptime {_uptime(muestra.sys_uptime)} · consulta {muestra.marca_tiempo}"
                ),
                html.P(muestra.sys_descr or ""),
                _tabla_interfaces(muestra),
            ]
        )
        if muestra.ancho_contador == 32:
            piezas.insert(-1, html.P("Contadores de 32 bits: el agente no entregó ifHC*."))
    relacionados = [fila for fila in incidentes.listar(dispositivo=nodo.nombre) if fila["estado"] == "abierto"][:8]
    piezas.append(html.H4("Incidentes abiertos"))
    piezas.append(_incidentes_html(relacionados) if relacionados else html.P("Ninguno."))
    return html.Div(piezas)


def _panel_enlace(inventario: Inventario, sondeador: Sondeador, incidentes: GestorIncidentes, seleccionado: str | None):
    foto = sondeador.instantanea()
    enlace = foto.enlaces.get(seleccionado or "")
    if enlace is None:
        return html.P("Selecciona un enlace de la topología.")
    piezas = [
        html.H3(enlace.identificador),
        html.P(
            f"{enlace.extremo_a.nodo} {enlace.extremo_a.interfaz} ({MARCA.get(enlace.extremo_a.estado, enlace.extremo_a.estado)})"
            f" — {enlace.extremo_b.nodo} {enlace.extremo_b.interfaz} ({MARCA.get(enlace.extremo_b.estado, enlace.extremo_b.estado)})"
        ),
        html.P(f"Estado del enlace: {MARCA.get(enlace.estado, enlace.estado)} · {ALCANCE.get(enlace.alcance, enlace.alcance)}"),
        html.P("Este estado es el de los puertos, no el de la VPN."),
        html.P(f"Último cambio: {enlace.ultimo_cambio or '—'}"),
        html.P("Vigilado." if enlace.vigilado else "No abre incidente: loopback, gestión o sin agente."),
    ]
    relacionados = [fila for fila in incidentes.listar() if fila.get("enlace") == enlace.identificador][:8]
    piezas.append(html.H4("Incidentes del enlace"))
    piezas.append(_incidentes_html(relacionados) if relacionados else html.P("Ninguno."))
    return html.Div(piezas)


def crear_aplicacion(configuracion, inventario: Inventario, anotaciones: Anotaciones, sondeador: Sondeador, incidentes: GestorIncidentes) -> Dash:
    elementos, firma = construir_elementos(inventario, anotaciones)
    firma_publicada = {"valor": firma}
    foto = sondeador.instantanea()
    hoja = construir_hoja(inventario, anotaciones, foto.enlaces, _estados_visuales(inventario, foto))
    opciones_nodo = [{"label": "Todos los dispositivos", "value": "todos"}] + [
        {"label": nodo.nombre, "value": nodo.nombre} for nodo in inventario.nodos.values()
    ]
    aplicacion = Dash(
        __name__,
        assets_folder=str(CARPETA / "assets"),
        title=f"NMS {inventario.nombre}",
        update_title=None,
    )
    aplicacion.layout = html.Div(
        className="pagina",
        children=[
            html.Header(
                className="barra",
                children=[
                    html.Div(id="resumen", children=_resumen(inventario, sondeador, incidentes.contar_abiertos())),
                    html.A(
                        "Grafana",
                        href=configuracion.url_grafana,
                        target="_blank",
                        rel="noopener",
                        className="enlace-grafana",
                    ),
                ],
            ),
            _leyenda(),
            html.Div(
                className="cuerpo",
                children=[
                    html.Div(
                        className="mapa",
                        children=[
                            cito.Cytoscape(
                                id="topologia",
                                elements=elementos,
                                stylesheet=hoja,
                                layout={"name": "preset", "fit": True, "padding": 40},
                                style={"width": "100%", "height": "70vh"},
                                minZoom=0.15,
                                maxZoom=3.5,
                                userZoomingEnabled=True,
                                userPanningEnabled=True,
                                boxSelectionEnabled=True,
                                wheelSensitivity=0.2,
                            )
                        ],
                    ),
                    html.Aside(
                        className="lateral",
                        children=[
                            html.Section(id="panel-nodo", children=_panel_nodo(inventario, sondeador, incidentes, None)),
                            html.Section(id="panel-enlace", className="panel-enlace", children=_panel_enlace(inventario, sondeador, incidentes, None)),
                        ],
                    ),
                ],
            ),
            html.Section(
                className="incidentes",
                children=[
                    html.H2("Incidentes"),
                    html.Div(
                        className="filtros",
                        children=[
                            dcc.Dropdown(id="filtro-estado", options=[
                                {"label": "Todos", "value": "todos"},
                                {"label": "Abiertos", "value": "abierto"},
                                {"label": "Recuperados", "value": "recuperado"},
                            ], value="todos", clearable=False),
                            dcc.Dropdown(id="filtro-dispositivo", options=opciones_nodo, value="todos", clearable=False),
                        ],
                    ),
                    html.Div(id="tabla-incidentes", children=_incidentes_html(incidentes.listar())),
                ],
            ),
            dcc.Interval(id="reloj", interval=int(configuracion.intervalo * 1000), n_intervals=0),
            dcc.Store(id="seleccion"),
        ],
    )

    @aplicacion.callback(
        Output("seleccion", "data"),
        Input("topologia", "tapNodeData"),
        Input("topologia", "tapEdgeData"),
        prevent_initial_call=True,
    )
    def seleccionar(nodo, enlace):
        prop = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
        if prop.endswith("tapNodeData") and nodo and nodo.get("id"):
            return {"tipo": "nodo", "id": nodo["id"]}
        if prop.endswith("tapEdgeData") and enlace and enlace.get("id"):
            return {"tipo": "enlace", "id": enlace["id"]}
        return no_update

    @aplicacion.callback(
        Output("topologia", "elements"),
        Output("topologia", "stylesheet"),
        Output("resumen", "children"),
        Output("panel-nodo", "children"),
        Output("panel-enlace", "children"),
        Output("tabla-incidentes", "children"),
        Input("reloj", "n_intervals"),
        Input("seleccion", "data"),
        Input("filtro-estado", "value"),
        Input("filtro-dispositivo", "value"),
    )
    def refrescar(_n, seleccion, filtro_estado, filtro_dispositivo):
        foto = sondeador.instantanea()
        nuevos, firma = construir_elementos(inventario, anotaciones)
        salida_elementos = no_update
        if firma != firma_publicada["valor"]:
            firma_publicada["valor"] = firma
            salida_elementos = nuevos
        hoja_nueva = construir_hoja(inventario, anotaciones, foto.enlaces, _estados_visuales(inventario, foto))
        seleccionado = (seleccion or {}).get("id")
        tipo = (seleccion or {}).get("tipo")
        return (
            salida_elementos,
            hoja_nueva,
            _resumen(inventario, sondeador, incidentes.contar_abiertos()),
            _panel_nodo(inventario, sondeador, incidentes, seleccionado if tipo == "nodo" else None),
            _panel_enlace(inventario, sondeador, incidentes, seleccionado if tipo == "enlace" else None),
            _incidentes_html(incidentes.listar(filtro_estado, filtro_dispositivo)),
        )

    return aplicacion


def _estados_visuales(inventario: Inventario, foto) -> dict[str, str]:
    estados = {}
    for nombre, nodo in inventario.nodos.items():
        if not nodo.admite_snmp:
            continue
        muestra = foto.nodos.get(nombre)
        if muestra is None:
            estados[nombre] = "UNKNOWN"
        elif not muestra.alcanzable:
            estados[nombre] = "UNREACHABLE"
        else:
            estados[nombre] = _estado_nodo(foto, nombre)
    return estados


def _estado_nodo(foto, nombre: str) -> str:
    """El color del nodo resume sus puertos vigilados, no sustituye el panel."""
    estados = []
    for enlace in foto.enlaces.values():
        for extremo in (enlace.extremo_a, enlace.extremo_b):
            if extremo.nodo == nombre and extremo.tiene_snmp:
                estados.append(extremo.estado)
    if not estados:
        return "UNKNOWN"
    if any(estado == "DOWN" for estado in estados):
        return "DOWN"
    if any(estado == "ADMIN_DOWN" for estado in estados):
        return "ADMIN_DOWN"
    if any(estado == "DEGRADED" for estado in estados):
        return "DEGRADED"
    if all(estado == "UP" for estado in estados):
        return "UP"
    if any(estado == "UNREACHABLE" for estado in estados):
        return "UNREACHABLE"
    return "UNKNOWN"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    configuracion = cargar_configuracion()
    REGISTRO.info("Arranque %s", configuracion.texto_publico())
    inventario = cargar_inventario(configuracion.ruta_topologia, configuracion.ruta_despliegue)
    anotaciones = cargar_anotaciones(configuracion.ruta_anotaciones)
    base = BaseDatos(configuracion.ruta_sqlite)
    notificador = crear_notificador(configuracion)
    incidentes = GestorIncidentes(base, notificador, configuracion.muestras_incidente)
    snmp = GestorSnmp(
        configuracion.comunidad_snmp,
        configuracion.puerto_snmp,
        configuracion.timeout_snmp,
        configuracion.reintentos_snmp,
        configuracion.cache_indices_segundos,
    )
    sondeador = Sondeador(
        inventario,
        snmp,
        incidentes,
        configuracion.intervalo,
        configuracion.concurrencia,
    )
    sondeador.iniciar()
    aplicacion = crear_aplicacion(configuracion, inventario, anotaciones, sondeador, incidentes)
    try:
        aplicacion.run(host=configuracion.host, port=configuracion.puerto, debug=False, use_reloader=False)
    finally:
        sondeador.detener()


if __name__ == "__main__":
    main()

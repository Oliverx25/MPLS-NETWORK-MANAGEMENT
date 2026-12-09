"""Interfaz Dash y punto donde se arma el NMS.

main() une las piezas en este orden: la configuración lee nms/.env; el
inventario sale del YAML de Containerlab; las posiciones salen de las
anotaciones de TopoViewer; SQLite guarda incidentes; el notificador (en
este laboratorio, CallMeBot) queda fuera del sondeo; el gestor de incidentes
confirma fallas y pide el aviso; el gestor SNMP consulta a los CHR; el
sondeador corre en un hilo y publica la última muestra. La interfaz solo
lee esa muestra: un refresco del navegador no lanza otra consulta SNMP.
"""

from __future__ import annotations

import logging
from pathlib import Path

import dash_cytoscape as cito
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update

from alertas import ETIQUETA, nivel_de_alerta
from config import cargar_configuracion
from control_enlace import ControlError, aplicar, resolver
from simulacion import cortar_trafico, fijar_snmp, restaurar_trafico
from servicios import SERVICIOS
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


def _marca_visible(marca: str | None) -> str:
    """Recorta el ISO del sondeo para que el chip quepa en la barra."""
    if not marca:
        return "aún no hay sondeo"
    texto = marca.replace("T", " ")
    if texto.endswith("Z"):
        texto = texto[:-1]
    if "+" in texto:
        texto = texto.split("+", 1)[0]
    if len(texto) >= 19:
        texto = texto[:16]
    return f"{texto} UTC"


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


def _sid_legible(sid) -> str:
    if not sid:
        return ""
    texto = str(sid).strip()
    if any(marca in texto for marca in ("<", ">", "Message to", "%0A", "http", "\n")):
        return ""
    if len(texto) > 200:
        return ""
    return texto


def _aviso(fila: dict, fase: str) -> str:
    if fase == "recuperacion" and fila.get("estado") == "abierto":
        return "—"
    clave = "deteccion" if fase == "deteccion" else "recuperacion"
    clasificacion = fila.get(f"notificacion_{clave}") or "pendiente"
    sid = _sid_legible(fila.get(f"sid_{clave}"))
    if fila.get(f"entregado_{clave}"):
        return f"entregada {sid}".strip()
    if clasificacion == "modo_prueba":
        return "modo prueba, no enviado"
    if clasificacion == "sin_credenciales":
        return "sin credenciales"
    if clasificacion == "fallo":
        return "fallo de envío"
    if clasificacion == "error":
        return "error de envío"
    if clasificacion == "solicitado":
        return "solicitado, no entregado"
    if clasificacion == "aceptada":
        return f"aceptada {sid}".strip()
    if clasificacion == "politica":
        return "ventana de 24 h"
    if clasificacion == "autenticacion":
        return "token inválido"
    if clasificacion == "permiso":
        return "sin acceso a la cuenta"
    if clasificacion == "destinatario":
        return "destinatario no autorizado"
    if clasificacion == "limite":
        return "límite de solicitudes"
    if clasificacion == "timeout_lectura":
        return "timeout de lectura"
    if clasificacion == "timeout_conexion":
        return "timeout de conexión"
    if clasificacion == "inesperada":
        return "respuesta inesperada"
    if clasificacion == "configuracion":
        return "error de configuración"
    return clasificacion


def _marca_alerta(texto: str, nivel: str):
    return html.Span(texto, className=f"marca marca-{nivel}")


def _niveles_fila(fila: dict) -> tuple[str, str]:
    clase = nivel_de_alerta(
        "deteccion",
        fila.get("severidad"),
        fila.get("tipo"),
        fila.get("estado_observado"),
    )
    if fila.get("estado") == "recuperado":
        return "recuperado", clase
    return clase, clase


def _chip(titulo: str, valor, clase: str = ""):
    return html.Div(
        className=f"chip {clase}".strip(),
        children=[html.Span(titulo, className="chip-titulo"), html.Strong(str(valor), className="chip-valor")],
    )


def _leyenda():
    items = [
        ("operativo", "operativo"),
        ("caido", "caído"),
        ("admin", "admin"),
        ("degradado", "degradado"),
        ("desconocido", "sin dato"),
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
            _chip("Última actualización", _marca_visible(foto.marca_tiempo)),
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


def _incidentes_html(filas: list[dict]) -> html.Div:
    cuerpo = []
    for fila in filas:
        estado_visual, clase = _niveles_fila(fila)
        cuerpo.append(
            html.Tr(
                className=f"fila-{estado_visual}",
                children=[
                    html.Td(fila["id"]),
                    html.Td(_marca_alerta("Recuperado" if estado_visual == "recuperado" else "Abierto", estado_visual)),
                    html.Td(_marca_alerta(ETIQUETA[clase], clase)),
                    html.Td(fila["tipo"]),
                    html.Td(fila.get("dispositivo") or "—"),
                    html.Td(fila.get("enlace") or fila.get("interfaz") or "—"),
                    html.Td(MARCA.get(fila.get("estado_observado"), fila.get("estado_observado"))),
                    html.Td(_marca_visible(fila.get("inicio")) if fila.get("inicio") else "—"),
                    html.Td(_marca_visible(fila.get("recuperacion")) if fila.get("recuperacion") else "—"),
                    html.Td(formato_duracion(fila.get("duracion_segundos"))),
                    html.Td(f"detección: {_aviso(fila, 'deteccion')} · recuperación: {_aviso(fila, 'recuperacion')}"),
                ],
            )
        )
    if not cuerpo:
        cuerpo.append(html.Tr([html.Td("Sin incidentes para este filtro", colSpan=11)]))
    return html.Div(
        className="tabla-scroll",
        children=[
            html.Table(
                className="tabla",
                children=[
                    html.Thead(
                        html.Tr(
                            [
                                html.Th(titulo)
                                for titulo in (
                                    "Id",
                                    "Estado",
                                    "Alerta",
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
        ],
    )


def _panel_servicios(observados) -> html.Div:
    if not observados:
        return html.P("Sonda de sedes en curso.", className="meta")
    return html.Ul(
        className="leyenda-alertas",
        children=[
            html.Li(
                className=f"marca marca-{'comunicacion' if item.cortado else 'recuperado'}",
                children=f"{item.nombre}: {'sin comunicación' if item.cortado else 'llega al servidor'}",
            )
            for item in observados
        ],
    )


def _opciones_control(inventario: Inventario) -> list[dict]:
    opciones = []
    for enlace in inventario.enlaces:
        try:
            pares = resolver(inventario, [enlace.identificador])
        except ControlError:
            continue
        extremos = " — ".join(f"{nodo.nombre} {interfaz}" for nodo, interfaz in pares)
        opciones.append({"label": extremos, "value": enlace.identificador})
    return opciones


def _panel_nodo(inventario: Inventario, sondeador: Sondeador, incidentes: GestorIncidentes, seleccionado: str | None):
    if not seleccionado or seleccionado not in inventario.nodos:
        if seleccionado:
            return html.P("Grupo de la topología. Elige un nodo o un enlace.", className="aviso")
        return html.P("Selecciona un router o un enlace.", className="aviso")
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
        html.P(
            f"Rol {nodo.rol} · empresa {nodo.empresa or '—'} · sede {nodo.sede or '—'}",
            className="meta",
        ),
        html.P(
            f"Gestión {nodo.direccion_gestion or '—'} · {nodo.kind} · {nodo.imagen or 'sin imagen'}",
            className="meta",
        ),
        html.P(despliegue, className="meta"),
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
        return html.P("Selecciona un enlace de la topología.", className="aviso")
    piezas = [
        html.H3(enlace.identificador),
        html.P(
            f"{enlace.extremo_a.nodo} {enlace.extremo_a.interfaz} ({MARCA.get(enlace.extremo_a.estado, enlace.extremo_a.estado)})"
            f" — {enlace.extremo_b.nodo} {enlace.extremo_b.interfaz} ({MARCA.get(enlace.extremo_b.estado, enlace.extremo_b.estado)})",
            className="meta",
        ),
        html.P(
            f"Estado del enlace: {MARCA.get(enlace.estado, enlace.estado)} · {ALCANCE.get(enlace.alcance, enlace.alcance)}",
            className="meta",
        ),
        html.P("Este estado es el de los puertos, no el de la VPN.", className="meta"),
        html.P(f"Último cambio: {enlace.ultimo_cambio or '—'}", className="meta"),
        html.P(
            "Vigilado." if enlace.vigilado else "No abre incidente: loopback, gestión o sin agente.",
            className="meta",
        ),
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
    # El tema no sigue al sistema: la página declara solo esquema oscuro.
    aplicacion.index_string = """<!DOCTYPE html>
<html lang="es">
    <head>
        {%metas%}
        <title>{%title%}</title>
        {%favicon%}
        {%css%}
        <meta name="color-scheme" content="dark">
        <meta name="theme-color" content="#0e1218">
    </head>
    <body>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
    </body>
</html>
"""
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
            html.Div(
                className="cuerpo",
                children=[
                    html.Div(
                        className="mapa",
                        children=[
                            html.Div(
                                className="mapa-cabeza",
                                children=[
                                    html.H2("Topología", className="mapa-titulo"),
                                    _leyenda(),
                                ],
                            ),
                            cito.Cytoscape(
                                id="topologia",
                                elements=elementos,
                                stylesheet=hoja,
                                layout={"name": "preset", "fit": True, "padding": 72},
                                style={"width": "100%", "flex": "1 1 auto", "minHeight": 0},
                                minZoom=0.2,
                                maxZoom=3.5,
                                userZoomingEnabled=True,
                                userPanningEnabled=True,
                                boxSelectionEnabled=True,
                                wheelSensitivity=0.2,
                            ),
                        ],
                    ),
                    html.Aside(
                        className="lateral",
                        children=[
                            html.Section(
                                className="simulacion",
                                children=[
                                    html.H3("Simulación"),
                                    html.Div(id="estado-servicios", children=_panel_servicios(sondeador.servicios())),
                                    html.P(
                                        "Cortar SNMP apaga el agente. Cortar tráfico deja los puertos arriba y la alerta es corte de comunicación, no admin.",
                                        className="meta",
                                    ),
                                    dcc.Dropdown(
                                        id="sim-router",
                                        className="filtro-lista",
                                        options=[{"label": nodo.nombre, "value": nodo.nombre} for nodo in inventario.nodos_snmp()],
                                        value="ce1",
                                        clearable=False,
                                        searchable=False,
                                    ),
                                    html.Div(
                                        className="control-botones",
                                        children=[
                                            html.Button("Cortar SNMP", id="cortar-snmp", n_clicks=0, className="boton boton-bajar", type="button"),
                                            html.Button("Activar SNMP", id="activar-snmp", n_clicks=0, className="boton boton-subir", type="button"),
                                        ],
                                    ),
                                    dcc.Dropdown(
                                        id="sim-servicio",
                                        className="filtro-lista",
                                        options=[{"label": servicio.nombre, "value": servicio.identificador} for servicio in SERVICIOS],
                                        value="a",
                                        clearable=False,
                                        searchable=False,
                                    ),
                                    html.Div(
                                        className="control-botones",
                                        children=[
                                            html.Button("Cortar tráfico", id="cortar-trafico", n_clicks=0, className="boton boton-bajar", type="button"),
                                            html.Button("Restaurar tráfico", id="restaurar-trafico", n_clicks=0, className="boton boton-subir", type="button"),
                                        ],
                                    ),
                                    html.P(id="resultado-sim", className="resultado-control"),
                                ],
                            ),
                            html.Section(
                                className="control",
                                children=[
                                    html.H3("Puerto en administración"),
                                    html.P(
                                        "Apaga el puerto. Esa simulación sale como advertencia admin.",
                                        className="meta",
                                    ),
                                    dcc.Dropdown(
                                        id="control-enlace",
                                        className="filtro-lista",
                                        options=_opciones_control(inventario),
                                        value=None,
                                        clearable=False,
                                        placeholder="Elige un enlace",
                                    ),
                                    html.Div(
                                        className="control-botones",
                                        children=[
                                            html.Button("Bajar", id="bajar-enlace", n_clicks=0, className="boton boton-bajar", type="button"),
                                            html.Button("Subir", id="subir-enlace", n_clicks=0, className="boton boton-subir", type="button"),
                                        ],
                                    ),
                                    html.P(id="resultado-control", className="resultado-control"),
                                ],
                            ),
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
                    html.Ul(
                        className="leyenda-alertas",
                        children=[
                            html.Li(className="marca marca-recuperado", children="Recuperado"),
                            html.Li(className="marca marca-advertencia", children="Advertencia"),
                            html.Li(className="marca marca-critica", children="Falla crítica"),
                            html.Li(className="marca marca-comunicacion", children="Corte de comunicación"),
                        ],
                    ),
                    html.Div(
                        className="filtros",
                        children=[
                            html.Label(
                                className="filtro",
                                children=[
                                    html.Span("Estado", className="filtro-nombre"),
                                    dcc.Dropdown(
                                        id="filtro-estado",
                                        className="filtro-lista",
                                        options=[
                                            {"label": "Todos", "value": "todos"},
                                            {"label": "Abiertos", "value": "abierto"},
                                            {"label": "Recuperados", "value": "recuperado"},
                                        ],
                                        value="todos",
                                        clearable=False,
                                        searchable=False,
                                    ),
                                ],
                            ),
                            html.Label(
                                className="filtro",
                                children=[
                                    html.Span("Dispositivo", className="filtro-nombre"),
                                    dcc.Dropdown(
                                        id="filtro-dispositivo",
                                        className="filtro-lista",
                                        options=opciones_nodo,
                                        value="todos",
                                        clearable=False,
                                        searchable=False,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    html.Div(id="tabla-incidentes", children=_incidentes_html(incidentes.listar())),
                ],
            ),
            dcc.Interval(id="reloj", interval=int(configuracion.intervalo * 1000), n_intervals=0),
            dcc.Store(id="seleccion"),
        ],
    )

    identificadores = {opcion["value"] for opcion in _opciones_control(inventario)}

    @aplicacion.callback(
        Output("seleccion", "data"),
        Output("control-enlace", "value"),
        Input("topologia", "tapNodeData"),
        Input("topologia", "tapEdgeData"),
        prevent_initial_call=True,
    )
    def seleccionar(nodo, enlace):
        prop = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
        if prop.endswith("tapNodeData") and nodo and nodo.get("id"):
            return {"tipo": "nodo", "id": nodo["id"]}, no_update
        if prop.endswith("tapEdgeData") and enlace and enlace.get("id"):
            identificador = enlace["id"]
            elegido = identificador if identificador in identificadores else no_update
            return {"tipo": "enlace", "id": identificador}, elegido
        return no_update, no_update

    @aplicacion.callback(
        Output("resultado-control", "children"),
        Input("bajar-enlace", "n_clicks"),
        Input("subir-enlace", "n_clicks"),
        State("control-enlace", "value"),
        prevent_initial_call=True,
    )
    def controlar(_bajar, _subir, enlace_id):
        deshabilitar = ctx.triggered_id == "bajar-enlace"
        if not enlace_id:
            return html.Span("Elige un enlace.", className="resultado-error")
        try:
            hechos = aplicar(
                inventario,
                [enlace_id],
                deshabilitar,
                configuracion.ros_usuario,
                configuracion.ros_clave,
            )
        except ControlError as exc:
            return html.Span(str(exc), className="resultado-error")
        return html.Span(" · ".join(hechos), className="resultado-ok")

    @aplicacion.callback(
        Output("resultado-sim", "children"),
        Input("cortar-snmp", "n_clicks"),
        Input("activar-snmp", "n_clicks"),
        Input("cortar-trafico", "n_clicks"),
        Input("restaurar-trafico", "n_clicks"),
        State("sim-router", "value"),
        State("sim-servicio", "value"),
        prevent_initial_call=True,
    )
    def simular(_snmp_off, _snmp_on, _corta, _restaura, router, servicio):
        origen = ctx.triggered_id
        try:
            if origen == "cortar-snmp":
                texto = fijar_snmp(inventario, router, False, configuracion.ros_usuario, configuracion.ros_clave)
            elif origen == "activar-snmp":
                texto = fijar_snmp(inventario, router, True, configuracion.ros_usuario, configuracion.ros_clave)
            elif origen == "cortar-trafico":
                texto = cortar_trafico(inventario, servicio, configuracion.ros_usuario, configuracion.ros_clave)
            else:
                texto = restaurar_trafico(inventario, servicio, configuracion.ros_usuario, configuracion.ros_clave)
        except ControlError as exc:
            return html.Span(str(exc), className="resultado-error")
        return html.Span(texto, className="resultado-ok")

    @aplicacion.callback(
        Output("topologia", "elements"),
        Output("topologia", "stylesheet"),
        Output("resumen", "children"),
        Output("panel-nodo", "children"),
        Output("panel-enlace", "children"),
        Output("tabla-incidentes", "children"),
        Output("estado-servicios", "children"),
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
            _panel_servicios(sondeador.servicios()),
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


def _sonda_servicio(inventario: Inventario, configuracion):
    from simulacion import ping_destino

    def sonda(servicio):
        nodo = inventario.nodos.get(servicio.router)
        if nodo is None or not nodo.direccion_gestion:
            return None
        return ping_destino(
            nodo.direccion_gestion,
            servicio.destino,
            configuracion.ros_usuario,
            configuracion.ros_clave,
            origen=servicio.origen,
        )

    return sonda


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
        sonda=_sonda_servicio(inventario, configuracion),
    )
    sondeador.iniciar()
    aplicacion = crear_aplicacion(configuracion, inventario, anotaciones, sondeador, incidentes)
    try:
        aplicacion.run(host=configuracion.host, port=configuracion.puerto, debug=False, use_reloader=False)
    finally:
        sondeador.detener()


if __name__ == "__main__":
    main()

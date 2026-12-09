"""Texto de las notificaciones, independiente del proveedor.

Meta, Twilio y CallMeBot entregan este mismo cuerpo a WhatsApp. El marcado
usa solo la sintaxis nativa: negrita, cursiva y monoespaciado. La
clasificación sale de ``nivel_de_alerta``; este módulo no la modifica.
Los timestamps de SQLite siguen en UTC y aquí solo se convierten al
mostrarlos.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from alertas import nivel_de_alerta
from inventory import CATALOGO

REGISTRO = logging.getLogger("nms.notificacion")

ZONA_DEFECTO = "America/Mexico_City"
SEPARADOR = "━" * 14
PIE = "_NOC · MPLS Enterprise_"
LIMITE_TEXTO_META = 4096

MESES = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)
_LUGARES = {
    "America/Mexico_City": "Ciudad de México",
    "UTC": "UTC",
}
_ROLES = {
    "PE": "Provider Edge",
    "P": "Provider",
    "CE": "Customer Edge",
    "cliente": "Cliente",
    "externo": "Externo",
}
_ESTADOS = {
    "UP": "Operativo",
    "DOWN": "Fuera de servicio",
    "ADMIN_DOWN": "Deshabilitado administrativamente",
    "DEGRADED": "Degradado",
    "UNKNOWN": "Desconocido",
    "UNREACHABLE": "Sin respuesta SNMP",
    "RECOVERED": "Recuperado",
    "RECUPERADO": "Recuperado",
    "SIN_COMUNICACION": "Sin comunicación de la sede",
    "SIN_AGENTE": "Sin agente SNMP",
}
_SEVERIDAD = {
    "critica": "Crítica",
    "advertencia": "Advertencia",
    "comunicacion": "Corte de comunicación",
    "recuperado": "Recuperado",
}
_VACIOS = {"", "none", "null", "n/a", "na", "—", "-"}
_MARCAS = str.maketrans(
    {
        "*": "∗",
        "_": "＿",
        "`": "'",
        "~": "∼",
        "\r": " ",
        "\n": " ",
        "\t": " ",
    }
)
_ENLACE = re.compile(r"^([^:\s]+):([^:\s]+)--([^:\s]+):([^:\s]+)$")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_aviso_zona = False


def formatear_mensaje(
    *,
    fase: str,
    identificador: int | str,
    dispositivo: str | None,
    interfaz: str | None,
    enlace: str | None,
    estado: str,
    marca_tiempo: str,
    duracion: str | None = None,
    duracion_segundos: float | None = None,
    inicio: str | None = None,
    estado_operativo: str | None = None,
    severidad: str | None = None,
    tipo: str | None = None,
    zona: str | ZoneInfo | None = None,
) -> str:
    """Arma el aviso con la jerarquía de un NOC y el marcado de WhatsApp."""
    dispositivo_limpio = _presente(dispositivo)
    interfaz_limpia = _presente(interfaz)
    enlace_limpio = _presente(enlace)
    estado_limpio = _presente(estado) or ""
    zona_resuelta = resolver_zona(zona)
    nivel = nivel_de_alerta(fase, severidad, tipo, estado_limpio or None)
    recuperado = _es_recuperacion(fase, estado_limpio)
    emoji, titulo = encabezado_visual(fase, severidad, tipo, estado_limpio)
    duracion_texto = _duracion_visible(duracion_segundos, duracion) if recuperado else None
    texto = _bloques(
        f"{emoji} *{titulo}*\n*{_etiqueta(identificador)} · {_asunto(fase, tipo, estado_limpio)}*",
        SEPARADOR,
        _narrativa(fase, severidad, tipo, estado_limpio),
        _infraestructura(
            fase,
            tipo,
            estado_limpio,
            dispositivo_limpio,
            interfaz_limpia,
            enlace_limpio,
        ),
        _diagnostico(fase, severidad, tipo, estado_limpio, estado_operativo, nivel),
        _bloque_accion(_accion(fase, tipo, estado_limpio)),
        f"⏱ *Duración: {duracion_texto}*" if duracion_texto else None,
        SEPARADOR,
        _tiempo(recuperado, marca_tiempo, inicio, zona_resuelta),
        PIE,
    )
    if len(texto) > LIMITE_TEXTO_META:
        REGISTRO.warning(
            "Notificación de %s caracteres; Meta admite %s en un texto",
            len(texto),
            LIMITE_TEXTO_META,
        )
    return texto


def formatear_marca(marca: str, zona: str | ZoneInfo | None = None) -> str:
    """Fecha local ``09 dic 2026 · 02:54:17``. No resta un offset fijo."""
    zona_resuelta = resolver_zona(zona)
    local = _local(marca, zona_resuelta)
    if local is None:
        return _sanear(marca)
    return f"{_fecha(local)} · {_hora(local)}"


def formatear_duracion(segundos: float | None) -> str | None:
    """Duración del incidente ya abierto, no la latencia hasta detectarlo."""
    if segundos is None or segundos < 0:
        return None
    total = int(segundos)
    if total < 60:
        if total == 1:
            return "1 segundo"
        return f"{total} segundos"
    minutos, resto = divmod(total, 60)
    horas, minutos = divmod(minutos, 60)
    dias, horas = divmod(horas, 24)
    if dias:
        return f"{dias} d {horas} h" if horas else f"{dias} d"
    if horas:
        return f"{horas} h {minutos} min" if minutos else f"{horas} h"
    if resto:
        return f"{minutos} min {resto} s"
    return f"{minutos} min"


def presentar_estado(estado: str | None, *, actual: bool = False) -> str | None:
    """Traducción visible y, cuando aporta, el identificador interno."""
    codigo = _presente(estado)
    if codigo is None:
        return None
    clave = codigo.upper()
    nombre = _ESTADOS.get(clave)
    etiqueta = "Estado actual" if actual else "Estado"
    if nombre is None:
        return f"{etiqueta}: {_sanear(codigo)}"
    token = "recuperado" if clave == "RECUPERADO" else clave
    return f"{etiqueta}: {nombre} ({token})"


def presentar_severidad(nivel: str) -> str:
    """Etiqueta visible del nivel que ya calculó ``nivel_de_alerta``."""
    return _SEVERIDAD.get(nivel, _sanear(nivel) or nivel)


def presentar_interfaz(nodo: str, interfaz: str) -> str:
    return f"{presentar_nodo(nodo)}:{_sanear(interfaz)}"


def presentar_enlace(enlace: str | None, dispositivo: str | None = None) -> str | None:
    extremos = _extremos(enlace, None, dispositivo)
    if len(extremos) < 2 or not extremos[0][1] or not extremos[1][1]:
        return None
    izquierda = presentar_interfaz(extremos[0][0], extremos[0][1] or "")
    derecha = presentar_interfaz(extremos[1][0], extremos[1][1] or "")
    return f"{izquierda} ↔ {derecha}"


def encabezado_visual(
    fase: str,
    severidad: str | None,
    tipo: str | None,
    estado: str | None,
) -> tuple[str, str]:
    """Emoji y título. El nivel interno no se reescribe para caber en el título."""
    nivel = nivel_de_alerta(fase, severidad, tipo, _presente(estado))
    if nivel == "recuperado":
        if tipo == "dispositivo":
            return "🟢", "DISPOSITIVO RECUPERADO"
        if tipo == "servicio":
            return "🟢", "COMUNICACIÓN RESTABLECIDA"
        return "🟢", "ENLACE RESTABLECIDO"
    codigo = _codigo(estado)
    if codigo == "UNKNOWN":
        return "🔵", "INFORMACIÓN DE RED"
    if nivel == "comunicacion":
        if tipo == "servicio" or codigo == "SIN_COMUNICACION":
            return "🔵", "CORTE DE COMUNICACIÓN"
        return "🟡", "DISPOSITIVO INACCESIBLE"
    if nivel == "advertencia":
        if codigo == "DEGRADED":
            return "🟡", "ENLACE DEGRADADO"
        return "🟠", "ADVERTENCIA DE RED"
    return "🔴", "ALERTA CRÍTICA"


def resolver_zona(zona: str | ZoneInfo | None = None) -> ZoneInfo:
    """Lee ``NMS_NOTIFICATION_TIMEZONE`` si no se pasa una zona explícita."""
    if isinstance(zona, ZoneInfo):
        return zona
    clave = (zona or os.environ.get("NMS_NOTIFICATION_TIMEZONE") or "").strip()
    clave = clave or ZONA_DEFECTO
    try:
        return ZoneInfo(clave)
    except (ZoneInfoNotFoundError, ValueError):
        _avisar_zona(clave)
        if clave != ZONA_DEFECTO:
            try:
                return ZoneInfo(ZONA_DEFECTO)
            except ZoneInfoNotFoundError:
                return ZoneInfo("UTC")
        return ZoneInfo("UTC")


def presentar_nodo(nombre: str) -> str:
    return _sanear(nombre).upper()


def lugar_de(zona: ZoneInfo) -> str:
    clave = getattr(zona, "key", "") or ""
    if clave in _LUGARES:
        return _LUGARES[clave]
    ciudad = clave.split("/")[-1].replace("_", " ")
    return ciudad or "UTC"


def _avisar_zona(clave: str) -> None:
    global _aviso_zona
    if _aviso_zona:
        return
    _aviso_zona = True
    REGISTRO.warning(
        "Zona de notificación no disponible (%s); se usa %s",
        clave,
        ZONA_DEFECTO,
    )


def _presente(valor: str | None) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    if texto.lower() in _VACIOS:
        return None
    return texto


def _sanear(valor: str | None) -> str:
    if valor is None:
        return ""
    return " ".join(str(valor).translate(_MARCAS).split())


def _etiqueta(identificador: int | str) -> str:
    texto = _sanear(str(identificador).strip())
    if texto.upper().startswith("INC-"):
        return texto
    return f"INC-{texto}"


def _codigo(estado: str | None) -> str:
    return (estado or "").strip().upper()


def _es_recuperacion(fase: str, estado: str) -> bool:
    return fase == "recuperacion" or estado == "recuperado"


def _asunto(fase: str, tipo: str | None, estado: str) -> str:
    if _es_recuperacion(fase, estado):
        if tipo == "servicio":
            return "Comunicación restablecida"
        return "Incidente resuelto"
    codigo = _codigo(estado)
    if codigo == "ADMIN_DOWN" or tipo == "admin_down":
        return "Puerto deshabilitado"
    if codigo == "DEGRADED":
        return "Enlace degradado"
    if codigo == "UNREACHABLE" or tipo == "dispositivo":
        return "Sin respuesta SNMP"
    if codigo == "UNKNOWN":
        return "Estado desconocido"
    if tipo == "servicio" or codigo == "SIN_COMUNICACION":
        return "Sede sin acceso al servidor"
    return "Enlace fuera de servicio"


def _narrativa(fase: str, severidad: str | None, tipo: str | None, estado: str) -> str:
    if _es_recuperacion(fase, estado):
        if tipo == "servicio":
            return "Volvió la comunicación de la sede con su servidor."
        if tipo == "dispositivo":
            return "El dispositivo vuelve a responder a las consultas de administración."
        origen = nivel_de_alerta(
            "deteccion",
            severidad,
            tipo,
            None if estado == "recuperado" else estado or None,
        )
        if origen == "advertencia" and (tipo == "admin_down" or _codigo(estado) == "ADMIN_DOWN"):
            return "El puerto del enlace volvió a habilitarse."
        if origen == "advertencia":
            return "El enlace ya no se reporta degradado."
        if origen == "comunicacion":
            return "Volvió la comunicación con el equipo."
        return "El enlace vuelve a estar operativo."
    codigo = _codigo(estado)
    if tipo == "servicio" or codigo == "SIN_COMUNICACION":
        return (
            "La sede no llega a su servidor.\n"
            "No se ha confirmado la causa física del corte."
        )
    if codigo == "ADMIN_DOWN" or tipo == "admin_down":
        return (
            "Se deshabilitó administrativamente un puerto del enlace.\n"
            "No se ha confirmado una caída total del servicio."
        )
    if codigo == "DEGRADED":
        return (
            "El enlace presenta degradación.\n"
            "No se ha confirmado una caída total del servicio."
        )
    if codigo == "UNREACHABLE" or tipo == "dispositivo":
        return "El dispositivo dejó de responder a las consultas de administración."
    if codigo == "UNKNOWN":
        return (
            "No hay un estado operativo confirmado.\n"
            "No se declara una caída del servicio."
        )
    return "Se ha detectado una falla operativa en un enlace monitoreado."


def _accion(fase: str, tipo: str | None, estado: str) -> str | None:
    if _es_recuperacion(fase, estado):
        return None
    codigo = _codigo(estado)
    if codigo == "ADMIN_DOWN" or tipo == "admin_down":
        return None
    if codigo == "DEGRADED":
        return "Revisar errores y calidad del enlace."
    if codigo == "UNREACHABLE" or tipo == "dispositivo":
        return "Revisar conectividad de gestión y disponibilidad del agente SNMP."
    if tipo == "servicio" or codigo == "SIN_COMUNICACION":
        return "Revisar el camino de la sede hacia su servidor."
    if codigo == "UNKNOWN":
        return "Confirmar el estado del equipo antes de escalar."
    if codigo == "DOWN" or tipo == "enlace":
        return "Revisar interfaces y conectividad del enlace."
    return None


def _bloque_accion(texto: str | None) -> str | None:
    if not texto:
        return None
    return f"*Acción recomendada*\n{texto}"


def _diagnostico(
    fase: str,
    severidad: str | None,
    tipo: str | None,
    estado: str,
    estado_operativo: str | None,
    nivel: str,
) -> str:
    recuperado = _es_recuperacion(fase, estado)
    lineas = ["*Estado del incidente*" if recuperado else "*Diagnóstico*"]
    visible = _estado_en_diagnostico(estado, estado_operativo, recuperado)
    if visible:
        lineas.append(visible)
    if not recuperado:
        if _codigo(estado) == "UNKNOWN":
            lineas.append("Severidad: Sin confirmar")
        else:
            lineas.append(f"Severidad: {presentar_severidad(nivel)}")
    protocolo = "Sonda de servicio" if tipo == "servicio" else "SNMP"
    lineas.append(f"Detección: {protocolo}")
    return "\n".join(lineas)


def _estado_en_diagnostico(
    estado: str,
    estado_operativo: str | None,
    recuperado: bool,
) -> str | None:
    if recuperado:
        operativo = _presente(estado_operativo)
        if operativo:
            return presentar_estado(operativo, actual=True)
    return presentar_estado(estado, actual=recuperado)


def _infraestructura(
    fase: str,
    tipo: str | None,
    estado: str,
    dispositivo: str | None,
    interfaz: str | None,
    enlace: str | None,
) -> str | None:
    recuperado = _es_recuperacion(fase, estado)
    if tipo == "servicio":
        return _servicio(dispositivo, recuperado)
    extremos = _extremos(enlace, interfaz, dispositivo)
    if len(extremos) == 1 and not extremos[0][1]:
        return _dispositivo(extremos[0][0], recuperado)
    if extremos:
        return _enlace(extremos, recuperado)
    return None


def _dispositivo(nombre: str, recuperado: bool) -> str:
    titulo = "*Dispositivo recuperado*" if recuperado else "*Dispositivo afectado*"
    lineas = [titulo, _linea_nodo(nombre)]
    empresa = _linea_empresa([nombre])
    if empresa:
        lineas.append(empresa)
    return "\n".join(lineas)


def _enlace(extremos: list[tuple[str, str | None]], recuperado: bool) -> str:
    titulo = "*Infraestructura recuperada*" if recuperado else "*Infraestructura afectada*"
    lineas = [titulo]
    nodos: list[str] = []
    pares: list[str] = []
    for nodo, iface in extremos:
        visible = presentar_nodo(nodo)
        if visible and visible not in nodos:
            nodos.append(visible)
        if iface:
            pares.append(presentar_interfaz(nodo, iface))
    if len(nodos) >= 2:
        lineas.append(" ↔ ".join(nodos))
    elif nodos:
        lineas.append(nodos[0])
    if pares:
        lineas.append(f"```{' ↔ '.join(pares)}```")
    empresa = _linea_empresa([nodo for nodo, _ in extremos])
    if empresa:
        lineas.append(empresa)
    return "\n".join(lineas)


def _servicio(nombre: str | None, recuperado: bool) -> str | None:
    if not nombre:
        return None
    titulo = "*Servicio recuperado*" if recuperado else "*Servicio afectado*"
    lineas = [titulo, _resaltar_nodos(nombre)]
    empresa = _linea_empresa(_nodos_en_texto(nombre))
    if empresa:
        lineas.append(empresa)
    return "\n".join(lineas)


def _linea_nodo(nombre: str) -> str:
    visible = presentar_nodo(nombre)
    ficha = CATALOGO.get(nombre.strip().lower())
    rol = _ROLES.get(ficha.rol) if ficha is not None else None
    if rol:
        return f"{visible} · {rol}"
    return visible


def _linea_empresa(nodos: list[str]) -> str | None:
    empresas: list[str] = []
    for nombre in nodos:
        ficha = CATALOGO.get(nombre.strip().lower())
        if ficha is None or not ficha.empresa or ficha.empresa == "ISP":
            continue
        if ficha.empresa not in empresas:
            empresas.append(ficha.empresa)
    if not empresas:
        return None
    if len(empresas) == 1:
        return f"Empresa {empresas[0]}"
    return "Empresas " + " · ".join(empresas)


def _nodos_en_texto(texto: str) -> list[str]:
    vistos: list[str] = []
    for token in _TOKEN.findall(texto):
        clave = token.lower()
        if clave in CATALOGO and clave not in vistos:
            vistos.append(clave)
    return vistos


def _resaltar_nodos(texto: str) -> str:
    limpio = " ".join(str(texto).translate(_MARCAS).split())

    def reemplazo(coincidencia: re.Match[str]) -> str:
        token = coincidencia.group(0)
        if token.lower() in CATALOGO:
            return presentar_nodo(token)
        return token

    return _TOKEN.sub(reemplazo, limpio)


def _extremos(
    enlace: str | None,
    interfaz: str | None,
    dispositivo: str | None,
) -> list[tuple[str, str | None]]:
    pares: list[tuple[str, str | None]] = []
    if enlace:
        coincidencia = _ENLACE.match(enlace.strip())
        if coincidencia:
            pares = [
                (coincidencia.group(1), coincidencia.group(2)),
                (coincidencia.group(3), coincidencia.group(4)),
            ]
    if not pares and interfaz:
        for parte in interfaz.split(","):
            parte = parte.strip()
            if not parte:
                continue
            if ":" in parte:
                nodo, iface = parte.split(":", 1)
                if nodo.strip() and iface.strip():
                    pares.append((nodo.strip(), iface.strip()))
                    continue
            pares.append((parte, None))
    if not pares and dispositivo:
        nodos = [parte.strip() for parte in dispositivo.split(",") if parte.strip()]
        if nodos and all(" " not in nodo and "→" not in nodo for nodo in nodos):
            pares = [(nodo, None) for nodo in nodos]
    return _ordenar(pares, dispositivo)


def _ordenar(
    extremos: list[tuple[str, str | None]],
    dispositivo: str | None,
) -> list[tuple[str, str | None]]:
    """El identificador del enlace va ordenado; la vista sigue el orden del incidente."""
    if not dispositivo or len(extremos) < 2:
        return extremos
    preferidos = [parte.strip().lower() for parte in dispositivo.split(",") if parte.strip()]
    if len(preferidos) < 2:
        return extremos
    rango = {nombre: indice for indice, nombre in enumerate(preferidos)}
    if any(extremo[0].lower() not in rango for extremo in extremos):
        return extremos
    return sorted(extremos, key=lambda extremo: rango[extremo[0].lower()])


def _duracion_visible(segundos: float | None, texto: str | None) -> str | None:
    if segundos is not None:
        return formatear_duracion(segundos)
    limpio = _presente(texto)
    if limpio is None or limpio.lower() == "en curso":
        return None
    return _sanear(limpio)


def _tiempo(recuperado: bool, marca: str, inicio: str | None, zona: ZoneInfo) -> str:
    if not recuperado:
        return _reloj(marca, zona)
    return _cierre(inicio, marca, zona)


def _reloj(marca: str, zona: ZoneInfo) -> str:
    local = _local(marca, zona)
    if local is None:
        return f"🕒 {_sanear(marca)}\n_Hora de {lugar_de(zona)}_"
    return f"🕒 {_fecha(local)} · {_hora(local)}\n_Hora de {lugar_de(zona)}_"


def _cierre(inicio: str | None, fin: str, zona: ZoneInfo) -> str:
    local_ini = _local(inicio, zona) if inicio else None
    local_fin = _local(fin, zona)
    if local_ini and local_fin and local_ini.date() == local_fin.date():
        return "\n".join(
            (
                f"Inicio: {_hora(local_ini)}",
                f"Resolución: {_hora(local_fin)}",
                f"{_fecha(local_fin)} · {lugar_de(zona)}",
            )
        )
    lineas: list[str] = []
    if local_ini:
        lineas.append(f"Inicio: {_fecha(local_ini)} · {_hora(local_ini)}")
    if local_fin:
        lineas.append(f"Resolución: {_fecha(local_fin)} · {_hora(local_fin)}")
    if lineas:
        lineas.append(f"_Hora de {lugar_de(zona)}_")
        return "\n".join(lineas)
    return _reloj(fin, zona)


def _local(marca: str | None, zona: ZoneInfo) -> datetime | None:
    instante = _parsear(marca)
    if instante is None:
        return None
    return instante.astimezone(zona)


def _parsear(marca: str | None) -> datetime | None:
    if not marca or not str(marca).strip():
        return None
    texto = str(marca).strip()
    if texto.endswith("Z"):
        texto = texto[:-1] + "+00:00"
    try:
        instante = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    return instante


def _fecha(momento: datetime) -> str:
    return f"{momento.day:02d} {MESES[momento.month - 1]} {momento.year}"


def _hora(momento: datetime) -> str:
    return f"{momento.hour:02d}:{momento.minute:02d}:{momento.second:02d}"


def _bloques(*partes: str | None) -> str:
    salida = [parte.strip("\n") for parte in partes if parte and parte.strip()]
    return "\n\n".join(salida)

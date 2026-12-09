"""Cuatro alertas del NMS: crítica, advertencia, corte y recuperación.

La bitácora y el texto de WhatsApp usan la misma clasificación.
"""

from __future__ import annotations

TITULO = {
    "recuperado": "SERVICIO RECUPERADO",
    "advertencia": "ADVERTENCIA",
    "critica": "FALLA CRÍTICA",
    "comunicacion": "CORTE DE COMUNICACIÓN",
}
ETIQUETA = {
    "recuperado": "Recuperado",
    "advertencia": "Advertencia",
    "critica": "Falla crítica",
    "comunicacion": "Corte de comunicación",
}
RESUMEN = {
    "advertencia": "Puerto apagado en administración o enlace degradado. No es una caída total.",
    "critica": "El enlace no pasa tráfico.",
    "comunicacion": "No hay respuesta SNMP. Se cortó la comunicación con el equipo.",
}
RECUPERACION = {
    "advertencia": "Volvió el puerto que estaba en advertencia.",
    "critica": "Volvió el enlace que estaba caído.",
    "comunicacion": "Volvió la comunicación con el equipo.",
    "recuperado": "El servicio volvió a responder.",
}
LECTURA = {
    "UP": "operativo",
    "DOWN": "caído",
    "ADMIN_DOWN": "admin",
    "DEGRADED": "degradado",
    "UNKNOWN": "desconocido",
    "UNREACHABLE": "inalcanzable",
    "recuperado": "recuperado",
    "SIN_COMUNICACION": "sin comunicación",
    "SIN_AGENTE": "sin agente",
}


def nivel_de_alerta(
    fase: str,
    severidad: str | None = None,
    tipo: str | None = None,
    estado: str | None = None,
) -> str:
    """recuperado, advertencia, critica o comunicacion."""
    if fase == "recuperacion" or estado == "recuperado":
        return "recuperado"
    if tipo in {"dispositivo", "servicio"} or estado in {"UNREACHABLE", "SIN_COMUNICACION"}:
        return "comunicacion"
    if severidad == "advertencia" or tipo == "admin_down" or estado in {"ADMIN_DOWN", "DEGRADED"}:
        return "advertencia"
    return "critica"


def resumen_alerta(
    fase: str,
    severidad: str | None = None,
    tipo: str | None = None,
    estado: str | None = None,
) -> str:
    if tipo == "servicio" and (fase == "recuperacion" or estado == "recuperado"):
        return "Volvió la comunicación de la sede con su servidor."
    if tipo == "servicio":
        return "La sede no llega a su servidor. Se cortó la comunicación del tráfico."
    if fase == "recuperacion" or estado == "recuperado":
        origen = nivel_de_alerta("deteccion", severidad, tipo, None if estado == "recuperado" else estado)
        return RECUPERACION[origen]
    return RESUMEN[nivel_de_alerta(fase, severidad, tipo, estado)]

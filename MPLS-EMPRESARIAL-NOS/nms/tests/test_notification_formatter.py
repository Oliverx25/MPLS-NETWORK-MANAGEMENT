"""Presentación de WhatsApp. No abre incidentes ni llama a Meta."""

import re

from alertas import nivel_de_alerta
from config import cargar_configuracion
from notification_formatter import (
    LIMITE_TEXTO_META,
    SEPARADOR,
    encabezado_visual,
    formatear_duracion,
    formatear_marca,
    formatear_mensaje,
    presentar_enlace,
    presentar_estado,
    presentar_severidad,
)
from notifier import formatear_mensaje as formatear_desde_notificador

ZONA = "America/Mexico_City"
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF]")


def _aviso(**cambios) -> str:
    datos = {
        "fase": "deteccion",
        "identificador": 30,
        "dispositivo": "pe1, p2",
        "interfaz": "pe1:ether4",
        "enlace": "p2:ether4--pe1:ether4",
        "estado": "ADMIN_DOWN",
        "marca_tiempo": "2026-12-09T08:54:17+00:00",
        "severidad": "advertencia",
        "tipo": "admin_down",
        "zona": ZONA,
    }
    datos.update(cambios)
    return formatear_mensaje(**datos)


def _recuperacion(**cambios) -> str:
    datos = {
        "fase": "recuperacion",
        "identificador": 30,
        "dispositivo": "pe1, p2",
        "interfaz": "pe1:ether4",
        "enlace": "p2:ether4--pe1:ether4",
        "estado": "recuperado",
        "marca_tiempo": "2026-12-09T08:54:52+00:00",
        "inicio": "2026-12-09T08:54:17+00:00",
        "duracion_segundos": 35,
        "estado_operativo": "UP",
        "severidad": "advertencia",
        "tipo": "admin_down",
        "zona": ZONA,
    }
    datos.update(cambios)
    return formatear_mensaje(**datos)


def _emojis(texto: str) -> list[str]:
    return _EMOJI.findall(texto)


def test_el_formateador_es_el_mismo_que_exporta_el_notificador():
    assert formatear_desde_notificador is formatear_mensaje


def test_alerta_critica():
    texto = _aviso(
        identificador=31,
        dispositivo="pe1, p",
        interfaz="pe1:ether3, p:ether2",
        enlace="p:ether2--pe1:ether3",
        estado="DOWN",
        marca_tiempo="2026-12-09T09:05:22+00:00",
        severidad="critica",
        tipo="enlace",
    )
    assert "🔴 *ALERTA CRÍTICA*" in texto
    assert "*INC-31 · Enlace fuera de servicio*" in texto
    assert "Se ha detectado una falla operativa en un enlace monitoreado." in texto
    assert "PE1 ↔ P" in texto
    assert "```PE1:ether3 ↔ P:ether2```" in texto
    assert "Estado: Fuera de servicio (DOWN)" in texto
    assert "Severidad: Crítica" in texto
    assert "Detección: SNMP" in texto
    assert "Revisar interfaces y conectividad del enlace." in texto
    assert "09 dic 2026 · 03:05:22" in texto
    assert "_Hora de Ciudad de México_" in texto
    assert texto.endswith("_NOC · MPLS Enterprise_")
    assert "caída total" not in texto
    assert "redirig" not in texto.lower()


def test_puerto_deshabilitado_administrativamente():
    texto = _aviso()
    assert "🟠 *ADVERTENCIA DE RED*" in texto
    assert "*INC-30 · Puerto deshabilitado*" in texto
    assert "No se ha confirmado una caída total del servicio." in texto
    assert "PE1 ↔ P2" in texto
    assert "```PE1:ether4 ↔ P2:ether4```" in texto
    assert "Estado: Deshabilitado administrativamente (ADMIN_DOWN)" in texto
    assert "Severidad: Advertencia" in texto
    assert "Acción recomendada" not in texto
    assert "ALERTA CRÍTICA" not in texto
    assert "09 dic 2026 · 02:54:17" in texto


def test_enlace_degradado():
    texto = _aviso(
        identificador=33,
        dispositivo="p, pe2",
        interfaz="p:ether3",
        enlace="p:ether3--pe2:ether2",
        estado="DEGRADED",
        severidad="advertencia",
        tipo="enlace",
    )
    assert "🟡 *ENLACE DEGRADADO*" in texto
    assert "No se ha confirmado una caída total del servicio." in texto
    assert "Estado: Degradado (DEGRADED)" in texto
    assert "Severidad: Advertencia" in texto
    assert "Revisar errores y calidad del enlace." in texto
    assert "ALERTA CRÍTICA" not in texto
    assert nivel_de_alerta("deteccion", "advertencia", "enlace", "DEGRADED") == "advertencia"


def test_dispositivo_inaccesible():
    texto = _aviso(
        identificador=32,
        dispositivo="pe2",
        interfaz=None,
        enlace=None,
        estado="UNREACHABLE",
        marca_tiempo="2026-12-09T09:10:05+00:00",
        severidad="critica",
        tipo="dispositivo",
    )
    assert nivel_de_alerta("deteccion", "critica", "dispositivo", "UNREACHABLE") == "comunicacion"
    assert "🟡 *DISPOSITIVO INACCESIBLE*" in texto
    assert "*INC-32 · Sin respuesta SNMP*" in texto
    assert "dejó de responder a las consultas de administración" in texto
    assert "PE2 · Provider Edge" in texto
    assert "Estado: Sin respuesta SNMP (UNREACHABLE)" in texto
    assert "Severidad: Corte de comunicación" in texto
    assert "Crítica" not in texto
    assert "Revisar conectividad de gestión y disponibilidad del agente SNMP." in texto
    assert "Empresa" not in texto
    assert "09 dic 2026 · 03:10:05" in texto


def test_estado_desconocido_no_declara_caida():
    assert nivel_de_alerta("deteccion", None, "enlace", "UNKNOWN") == "critica"
    texto = _aviso(
        identificador=34,
        dispositivo="pe1",
        interfaz=None,
        enlace=None,
        estado="UNKNOWN",
        severidad=None,
        tipo="enlace",
    )
    assert "🔵 *INFORMACIÓN DE RED*" in texto
    assert "Estado: Desconocido (UNKNOWN)" in texto
    assert "Severidad: Sin confirmar" in texto
    assert "No se declara una caída del servicio." in texto
    assert "ALERTA CRÍTICA" not in texto
    assert "Fuera de servicio" not in texto
    assert encabezado_visual("deteccion", None, "enlace", "UNKNOWN") == ("🔵", "INFORMACIÓN DE RED")


def test_recuperacion_de_enlace():
    texto = _recuperacion(
        severidad="critica",
        tipo="enlace",
        estado_operativo="UP",
    )
    assert "🟢 *ENLACE RESTABLECIDO*" in texto
    assert "El enlace vuelve a estar operativo." in texto
    assert "*Infraestructura recuperada*" in texto
    assert "Estado actual: Operativo (UP)" in texto
    assert "⏱ *Duración: 35 segundos*" in texto
    assert "Inicio: 02:54:17" in texto
    assert "Resolución: 02:54:52" in texto
    assert "09 dic 2026 · Ciudad de México" in texto
    assert "Severidad:" not in texto
    assert "2026-12-09T08:54:17+00:00" not in texto


def test_recuperacion_administrativa_no_afirma_caida_previa():
    texto = _recuperacion()
    assert "El puerto del enlace volvió a habilitarse." in texto
    assert "fuera de servicio" not in texto.lower()


def test_recuperacion_de_dispositivo_y_de_servicio():
    dispositivo = _recuperacion(
        identificador=32,
        dispositivo="pe2",
        interfaz=None,
        enlace=None,
        duracion_segundos=90,
        severidad="critica",
        tipo="dispositivo",
        estado_operativo="UP",
    )
    assert "🟢 *DISPOSITIVO RECUPERADO*" in dispositivo
    assert "vuelve a responder a las consultas de administración" in dispositivo
    assert "PE2 · Provider Edge" in dispositivo
    servicio = _recuperacion(
        dispositivo="sede A → srv-a",
        interfaz=None,
        enlace=None,
        severidad="critica",
        tipo="servicio",
        estado_operativo="UP",
    )
    assert "🟢 *COMUNICACIÓN RESTABLECIDA*" in servicio
    assert "Volvió la comunicación de la sede con su servidor." in servicio
    assert "SRV-A" in servicio
    assert "Empresa A" in servicio
    assert "CUST" not in servicio


def test_corte_de_servicio_no_es_alerta_de_enlace():
    texto = _aviso(
        identificador=40,
        dispositivo="sede A → srv-a",
        interfaz=None,
        enlace=None,
        estado="SIN_COMUNICACION",
        severidad="critica",
        tipo="servicio",
    )
    assert nivel_de_alerta("deteccion", "critica", "servicio", "SIN_COMUNICACION") == "comunicacion"
    assert "🔵 *CORTE DE COMUNICACIÓN*" in texto
    assert "no llega a su servidor" in texto
    assert "No se ha confirmado la causa física del corte." in texto
    assert "Detección: Sonda de servicio" in texto
    assert "ALERTA CRÍTICA" not in texto
    assert "Fuera de servicio" not in texto
    assert "redirig" not in texto.lower()


def test_duraciones_legibles():
    assert formatear_duracion(8) == "8 segundos"
    assert formatear_duracion(1) == "1 segundo"
    assert formatear_duracion(35) == "35 segundos"
    assert formatear_duracion(35.9) == "35 segundos"
    assert formatear_duracion(110) == "1 min 50 s"
    assert formatear_duracion(724) == "12 min 4 s"
    assert formatear_duracion(300) == "5 min"
    assert formatear_duracion(2 * 3600 + 15 * 60) == "2 h 15 min"
    assert formatear_duracion(86400 + 3 * 3600) == "1 d 3 h"
    assert formatear_duracion(86400) == "1 d"
    assert formatear_duracion(0) == "0 segundos"
    assert formatear_duracion(None) is None
    assert formatear_duracion(-1) is None


def test_duracion_en_el_mensaje_segun_la_escala():
    corta = _recuperacion(duracion_segundos=8)
    media = _recuperacion(duracion_segundos=110)
    larga = _recuperacion(duracion_segundos=2 * 3600 + 15 * 60)
    assert "⏱ *Duración: 8 segundos*" in corta
    assert "⏱ *Duración: 1 min 50 s*" in media
    assert "⏱ *Duración: 2 h 15 min*" in larga
    assert "latencia" not in corta.lower()
    negativa = _recuperacion(duracion_segundos=-5)
    assert "Duración" not in negativa


def test_conversion_utc_a_ciudad_de_mexico():
    assert formatear_marca("2026-12-09T08:54:17+00:00", ZONA) == "09 dic 2026 · 02:54:17"
    assert formatear_marca("2026-12-09T08:54:17Z", ZONA) == "09 dic 2026 · 02:54:17"
    assert formatear_marca("2026-12-09T08:54:17", ZONA) == "09 dic 2026 · 02:54:17"
    verano = formatear_marca("2026-07-09T08:54:17+00:00", ZONA)
    assert verano == "09 jul 2026 · 02:54:17"
    julio = formatear_marca("2026-07-09T16:00:00+00:00", "America/New_York")
    enero = formatear_marca("2026-01-09T16:00:00+00:00", "America/New_York")
    assert julio == "09 jul 2026 · 12:00:00"
    assert enero == "09 ene 2026 · 11:00:00"


def test_la_zona_sale_del_entorno(monkeypatch):
    monkeypatch.setenv("NMS_NOTIFICATION_TIMEZONE", "America/New_York")
    texto = formatear_mensaje(
        fase="deteccion",
        identificador=1,
        dispositivo="pe1",
        interfaz=None,
        enlace=None,
        estado="UNREACHABLE",
        marca_tiempo="2026-07-09T16:00:00+00:00",
        severidad="critica",
        tipo="dispositivo",
    )
    assert "09 jul 2026 · 12:00:00" in texto
    assert "Hora de New York" in texto
    monkeypatch.delenv("NMS_NOTIFICATION_TIMEZONE", raising=False)
    local = formatear_marca("2026-12-09T08:54:17+00:00")
    assert local == "09 dic 2026 · 02:54:17"


def test_zona_invalida_no_impide_el_aviso(caplog):
    with caplog.at_level("WARNING", logger="nms.notificacion"):
        texto = _aviso(zona="Mars/Olympus")
    assert "INC-30" in texto
    assert "02:54:17" in texto
    assert "_NOC · MPLS Enterprise_" in texto
    assert any("Mars/Olympus" in rec.getMessage() for rec in caplog.records)


def test_configuracion_guarda_la_zona():
    personalizada = cargar_configuracion({"NMS_NOTIFICATION_TIMEZONE": "America/Cancun"})
    assert personalizada.zona_notificacion == "America/Cancun"
    assert "zona=America/Cancun" in personalizada.texto_publico()
    assert cargar_configuracion({}).zona_notificacion == ZONA


def test_incidentes_sin_campos_opcionales():
    texto = formatear_mensaje(
        fase="deteccion",
        identificador=3,
        dispositivo="   ",
        interfaz="—",
        enlace="N/A",
        estado="DOWN",
        marca_tiempo="2026-12-09T08:00:00+00:00",
        duracion=None,
        severidad="critica",
        tipo="enlace",
        zona=ZONA,
    )
    for ausente in ("None", "N/A", "null", "—", "Dispositivo:", "Interfaz:", "Enlace:"):
        assert ausente not in texto
    assert "*Infraestructura afectada*" not in texto
    assert "ALERTA CRÍTICA" in texto
    assert "INC-3" in texto


def test_nombres_de_dispositivos_e_interfaces():
    assert presentar_enlace("p2:ether4--pe1:ether4", "pe1, p2") == "PE1:ether4 ↔ P2:ether4"
    texto = _aviso(dispositivo="ce-b1, pe2", enlace="ce-b1:ether2--pe2:ether5", interfaz="ce-b1:ether2")
    assert "CE-B1 ↔ PE2" in texto
    assert "```CE-B1:ether2 ↔ PE2:ether5```" in texto
    assert "ce-b1" not in texto
    assert "Empresa B" in texto


def test_caracteres_especiales_no_rompen_el_marcado():
    texto = _aviso(
        dispositivo="pe1*_x, p2",
        interfaz="pe1*_x:eth_1",
        enlace="pe1*_x:eth_1--p2:ether4",
        estado="DOWN",
        severidad="critica",
        tipo="enlace",
    )
    assert "pe1*_x" not in texto
    assert "∗" in texto
    assert "＿" in texto
    assert texto.count("*") % 2 == 0
    assert texto.count("_") % 2 == 0
    assert texto.count("`") % 6 == 0
    assert "<b>" not in texto
    assert "\x1b" not in texto


def test_no_repite_extremos_ni_el_identificador_crudo():
    texto = _aviso()
    assert texto.count("ether4") == 2
    assert "--" not in texto
    assert "p2:ether4--pe1:ether4" not in texto
    assert "Dispositivo:" not in texto
    assert "Interfaz:" not in texto
    assert "Enlace:" not in texto
    assert "Provider Edge" not in texto
    assert "ISP" not in texto


def test_empresa_de_acceso_sin_inventar_vrf():
    texto = _aviso(
        dispositivo="ce1, pe1",
        interfaz="ce1:ether2",
        enlace="ce1:ether2--pe1:ether2",
        estado="DOWN",
        severidad="critica",
        tipo="enlace",
    )
    assert "CE1 ↔ PE1" in texto
    assert "Empresa A" in texto
    assert "CUST" not in texto
    assert "VRF" not in texto
    assert "ISP" not in texto


def test_formato_nativo_de_whatsapp_y_longitud():
    textos = (
        _aviso(
            dispositivo="pe1, p",
            enlace="p:ether2--pe1:ether3",
            estado="DOWN",
            severidad="critica",
            tipo="enlace",
        ),
        _aviso(),
        _aviso(estado="DEGRADED", severidad="advertencia", tipo="enlace"),
        _aviso(
            dispositivo="pe2",
            interfaz=None,
            enlace=None,
            estado="UNREACHABLE",
            severidad="critica",
            tipo="dispositivo",
        ),
        _recuperacion(severidad="critica", tipo="enlace"),
    )
    for texto in textos:
        assert 250 <= len(texto) <= 650
        assert len(texto) <= LIMITE_TEXTO_META == 4096
        assert 1 <= len(_emojis(texto)) <= 3
        assert SEPARADOR in texto
        assert texto.count(SEPARADOR) == 2
        assert len(SEPARADOR) <= 16
        assert "_NOC · MPLS Enterprise_" in texto
        assert not any(linea.startswith("#") for linea in texto.splitlines())
        assert "<" not in texto
        assert "2026-12-09T" not in texto
    assert presentar_estado("DOWN") == "Estado: Fuera de servicio (DOWN)"
    assert presentar_severidad("advertencia") == "Advertencia"
    assert presentar_severidad("comunicacion") == "Corte de comunicación"


def test_la_clasificacion_real_no_cambia():
    matriz = (
        ("deteccion", "critica", "enlace", "DOWN", "critica"),
        ("deteccion", "advertencia", "admin_down", "ADMIN_DOWN", "advertencia"),
        ("deteccion", "advertencia", "enlace", "DEGRADED", "advertencia"),
        ("deteccion", "critica", "dispositivo", "UNREACHABLE", "comunicacion"),
        ("deteccion", "critica", "servicio", "SIN_COMUNICACION", "comunicacion"),
        ("recuperacion", "critica", "enlace", "recuperado", "recuperado"),
        ("recuperacion", "critica", "dispositivo", "recuperado", "recuperado"),
    )
    for fase, severidad, tipo, estado, nivel in matriz:
        assert nivel_de_alerta(fase, severidad, tipo, estado) == nivel
    critico = _aviso(
        dispositivo="pe1, p",
        enlace="p:ether2--pe1:ether3",
        estado="DOWN",
        severidad="critica",
        tipo="enlace",
    )
    assert "ALERTA CRÍTICA" in critico
    assert "Severidad: Crítica" in critico
    assert "ADVERTENCIA DE RED" not in critico


def test_cruce_de_medianoche_en_la_zona_local():
    texto = _recuperacion(
        inicio="2026-12-09T05:59:00+00:00",
        marca_tiempo="2026-12-09T06:01:30+00:00",
        duracion_segundos=150,
        severidad="critica",
        tipo="enlace",
    )
    assert "Inicio: 08 dic 2026 · 23:59:00" in texto
    assert "Resolución: 09 dic 2026 · 00:01:30" in texto
    assert "⏱ *Duración: 2 min 30 s*" in texto


def test_duracion_heredada_si_no_hay_segundos():
    texto = _recuperacion(duracion_segundos=None, duracion="5 min 0 s")
    assert "Duración: 5 min 0 s" in texto
    assert _recuperacion(duracion_segundos=None, duracion="en curso").count("Duración") == 0

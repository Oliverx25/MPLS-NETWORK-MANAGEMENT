"""Vista previa local de las notificaciones.

No abre incidentes, no escribe SQLite y no llama a WhatsApp.
"""

from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from notification_formatter import formatear_duracion, formatear_mensaje

ZONA = "America/Mexico_City"


def _aviso(**cambios) -> str:
    datos = {
        "fase": "deteccion",
        "identificador": 30,
        "dispositivo": None,
        "interfaz": None,
        "enlace": None,
        "estado": "UNKNOWN",
        "marca_tiempo": "2026-12-09T08:54:17+00:00",
        "severidad": None,
        "tipo": None,
        "zona": ZONA,
    }
    datos.update(cambios)
    return formatear_mensaje(**datos)


def main() -> None:
    variantes = (
        (
            "Advertencia administrativa",
            _aviso(
                identificador=30,
                dispositivo="pe1, p2",
                interfaz="pe1:ether4",
                enlace="p2:ether4--pe1:ether4",
                estado="ADMIN_DOWN",
                severidad="advertencia",
                tipo="admin_down",
            ),
        ),
        (
            "Alerta crítica",
            _aviso(
                identificador=31,
                dispositivo="pe1, p",
                interfaz="pe1:ether3, p:ether2",
                enlace="p:ether2--pe1:ether3",
                estado="DOWN",
                marca_tiempo="2026-12-09T09:05:22+00:00",
                severidad="critica",
                tipo="enlace",
            ),
        ),
        (
            "Enlace degradado",
            _aviso(
                identificador=33,
                dispositivo="p, pe2",
                interfaz="p:ether3",
                enlace="p:ether3--pe2:ether2",
                estado="DEGRADED",
                marca_tiempo="2026-12-09T09:08:41+00:00",
                severidad="advertencia",
                tipo="enlace",
            ),
        ),
        (
            "Dispositivo inaccesible",
            _aviso(
                identificador=32,
                dispositivo="pe2",
                estado="UNREACHABLE",
                marca_tiempo="2026-12-09T09:10:05+00:00",
                severidad="critica",
                tipo="dispositivo",
            ),
        ),
        (
            "Estado desconocido",
            _aviso(
                identificador=34,
                dispositivo="pe1",
                estado="UNKNOWN",
                marca_tiempo="2026-12-09T09:11:00+00:00",
                tipo="enlace",
            ),
        ),
        (
            "Puerto rehabilitado",
            _aviso(
                fase="recuperacion",
                identificador=30,
                dispositivo="pe1, p2",
                interfaz="pe1:ether4",
                enlace="p2:ether4--pe1:ether4",
                estado="recuperado",
                marca_tiempo="2026-12-09T08:54:52+00:00",
                inicio="2026-12-09T08:54:17+00:00",
                duracion_segundos=35,
                estado_operativo="UP",
                severidad="advertencia",
                tipo="admin_down",
            ),
        ),
        (
            "Enlace operativo restablecido",
            _aviso(
                fase="recuperacion",
                identificador=31,
                dispositivo="pe1, p",
                interfaz="pe1:ether3, p:ether2",
                enlace="p:ether2--pe1:ether3",
                estado="recuperado",
                marca_tiempo="2026-12-09T09:06:12+00:00",
                inicio="2026-12-09T09:05:22+00:00",
                duracion_segundos=50,
                estado_operativo="UP",
                severidad="critica",
                tipo="enlace",
            ),
        ),
        (
            "Dispositivo recuperado",
            _aviso(
                fase="recuperacion",
                identificador=32,
                dispositivo="pe2",
                estado="recuperado",
                marca_tiempo="2026-12-09T11:25:05+00:00",
                inicio="2026-12-09T09:10:05+00:00",
                duracion_segundos=2 * 3600 + 15 * 60,
                estado_operativo="UP",
                severidad="critica",
                tipo="dispositivo",
            ),
        ),
        (
            "Comunicación de sede",
            _aviso(
                identificador=40,
                dispositivo="sede A → srv-a",
                estado="SIN_COMUNICACION",
                marca_tiempo="2026-12-09T09:12:08+00:00",
                severidad="critica",
                tipo="servicio",
            ),
        ),
        (
            "Acceso de empresa",
            _aviso(
                identificador=41,
                dispositivo="ce1, pe1",
                interfaz="ce1:ether2",
                enlace="ce1:ether2--pe1:ether2",
                estado="DOWN",
                marca_tiempo="2026-12-09T09:16:44+00:00",
                severidad="critica",
                tipo="enlace",
            ),
        ),
    )
    print("Vista previa local. No se crearon incidentes ni se llamó a WhatsApp.")
    print("Zona de presentación: America/Mexico_City. SQLite sigue en UTC.")
    print()
    for titulo, texto in variantes:
        larga = max(texto.splitlines(), key=len)
        print(f"—— {titulo} ——  {len(texto)} caracteres, línea más larga {len(larga)}")
        print(texto)
        print()
    print("—— Duración del incidente ——")
    for segundos in (8, 35, 110, 724, 8100, 97200, -5):
        visible = formatear_duracion(float(segundos)) or "no se muestra"
        print(f"{segundos:>6} s  →  {visible}")


if __name__ == "__main__":
    main()

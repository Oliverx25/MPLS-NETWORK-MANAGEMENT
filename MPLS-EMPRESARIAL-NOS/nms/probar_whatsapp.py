"""Un envío de prueba por el proveedor activo.

No imprime tokens ni el encabezado Authorization.
El destinatario sale de la configuración (META_WHATSAPP_TO si el canal es Meta).

Desde el contenedor del NMS:

    python probar_whatsapp.py

Desde el anfitrión, solo el servicio NMS:

    docker compose -f nms/compose.yml exec nms python probar_whatsapp.py
"""

from __future__ import annotations

import logging
import sys

from config import cargar_configuracion
from notifier import crear_notificador

MENSAJE = (
    "✅ Integración exitosa.\n"
    "\n"
    "El NMS de la infraestructura MPLS está conectado a Meta WhatsApp Cloud API.\n"
    "\n"
    "Sistema de administración de redes operativo."
)


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    configuracion = cargar_configuracion()
    canal = configuracion.canal_resuelto()
    print(f"whatsapp_habilitado={'si' if configuracion.whatsapp_habilitado else 'no'}")
    print(f"proveedor={configuracion.whatsapp_proveedor or '(vacio)'}")
    print(f"canal={canal}")
    print(f"token={'presente' if configuracion.meta_token else 'ausente'}")
    print(f"phone_number_id={'presente' if configuracion.meta_phone_number_id else 'ausente'}")
    print(f"waba_id={'presente' if configuracion.meta_waba_id else 'ausente'}")
    print(f"destino={'presente' if configuracion.meta_hacia else 'ausente'}")
    print(f"version={configuracion.meta_version or 'ausente'}")
    if configuracion.whatsapp_proveedor == "meta" and canal != "meta":
        faltan = configuracion.claves_meta_faltantes() or "credenciales"
        print(f"No se envió. Configuración Meta incompleta: {faltan}.")
        print("El monitoreo SNMP no depende de este envío.")
        return 1
    if not configuracion.whatsapp_habilitado or canal in {"modo_prueba", "sin_credenciales"}:
        print(f"No se envió. Canal {canal}.")
        return 1
    resultado = crear_notificador(configuracion).enviar(MENSAJE)
    print(f"http={resultado.codigo_http if resultado.codigo_http is not None else '-'}")
    print(f"clasificacion={resultado.clasificacion}")
    print(f"wamid={resultado.sid or '-'}")
    if resultado.error:
        print(f"error={resultado.error}")
    if resultado.codigo_http == 200 and resultado.sid:
        print("Meta aceptó la solicitud. La entrega al teléfono queda pendiente de confirmación.")
        return 0
    print("La solicitud no fue aceptada. Revise el error clasificado, el token y la ventana de 24 h.")
    return 1


if __name__ == "__main__":
    sys.exit(main())

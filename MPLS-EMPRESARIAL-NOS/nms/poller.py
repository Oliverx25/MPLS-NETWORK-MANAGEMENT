"""Sondeo en un hilo, independiente del navegador.

Dash solo lee la instantánea publicada. El sondeo no vive en un callback.
"""

from __future__ import annotations

import logging
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures.thread import _threads_queues, _worker
from dataclasses import dataclass

from incident_manager import GestorIncidentes, nodos_desde_muestras
from inventory import Inventario
from link_monitor import EnlaceObservado, clasificar_interfaz, evaluar
from snmp_manager import GestorSnmp, MuestraNodo, muestra_inalcanzable

REGISTRO = logging.getLogger("nms.sondeo")


class _GrupoDaemon(ThreadPoolExecutor):
    """Los hilos del pool son daemon: si no, pytest y el apagado se quedan esperando."""

    def _adjust_thread_count(self):
        if self._idle_semaphore.acquire(timeout=0):
            return

        def despertar(_, q=self._work_queue):
            q.put(None)

        if len(self._threads) < self._max_workers:
            hilo = threading.Thread(
                name="%s_%d" % (self._thread_name_prefix or self, len(self._threads)),
                target=_worker,
                args=(weakref.ref(self, despertar), self._work_queue, self._initializer, self._initargs),
            )
            hilo.daemon = True
            hilo.start()
            self._threads.add(hilo)
            _threads_queues[hilo] = self._work_queue


@dataclass
class Instantanea:
    marca_tiempo: str
    nodos: dict[str, MuestraNodo]
    enlaces: dict[str, EnlaceObservado]
    general: str = "sin datos"


def _general(inventario: Inventario, nodos: dict[str, MuestraNodo], enlaces: list[EnlaceObservado], hay_muestras: bool, servicios=None) -> str:
    if not hay_muestras:
        return "sin datos"
    if servicios and any(servicio.cortado for servicio in servicios):
        return "falla"
    caida = any(enlace.vigilado and enlace.estado == "DOWN" for enlace in enlaces)
    inalcanzable = any(muestra.alcanzable is False for muestra in nodos.values())
    if caida or inalcanzable:
        return "falla"
    degradado = any(
        enlace.vigilado and enlace.estado in {"ADMIN_DOWN", "DEGRADED", "UNKNOWN", "UNREACHABLE"}
        for enlace in enlaces
    )
    if degradado:
        return "degradado"
    return "operativo"


class Sondeador:
    def __init__(self, inventario: Inventario, snmp: GestorSnmp, incidentes: GestorIncidentes, intervalo: float, concurrencia: int, sonda=None) -> None:
        self.inventario = inventario
        self._snmp = snmp
        self._incidentes = incidentes
        self.intervalo = intervalo
        self._grupo = _GrupoDaemon(max_workers=max(1, concurrencia), thread_name_prefix="snmp")
        self._parar = threading.Event()
        self._candado = threading.Lock()
        self._hilo: threading.Thread | None = None
        self._cambio: dict[str, str] = {}
        self._estado_previo: dict[str, str] = {}
        self._sonda = sonda
        self._servicios: list = []
        self._actual = self._publicar({}, "", hay_muestras=False)

    def iniciar(self) -> None:
        if self._hilo and self._hilo.is_alive():
            return
        self._hilo = threading.Thread(target=self._bucle, name="sondeo-nms", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        self._grupo.shutdown(wait=False, cancel_futures=True)

    def instantanea(self) -> Instantanea:
        with self._candado:
            return self._actual

    def ejecutar_ciclo(self) -> Instantanea:
        from database import ahora_iso

        marca = ahora_iso()
        muestras: dict[str, MuestraNodo] = {}
        futuros = {
            self._grupo.submit(self._consultar, nodo, marca): nodo
            for nodo in self.inventario.nodos_snmp()
        }
        for futuro in as_completed(futuros):
            nodo = futuros[futuro]
            try:
                muestras[nodo.nombre] = futuro.result()
            except Exception as exc:
                REGISTRO.warning("Fallo al sondear %s: %s", nodo.nombre, exc)
                muestras[nodo.nombre] = muestra_inalcanzable(
                    nodo.nombre, nodo.direccion_gestion, str(exc), marca
                )
        for muestra in muestras.values():
            if not muestra.alcanzable:
                continue
            for iface in muestra.interfaces.values():
                iface.estado = clasificar_interfaz(iface.admin, iface.oper, False)
        enlaces = evaluar(self.inventario, muestras)
        for enlace in enlaces:
            previo = self._estado_previo.get(enlace.identificador)
            if previo != enlace.estado:
                self._cambio[enlace.identificador] = marca
                self._estado_previo[enlace.identificador] = enlace.estado
            enlace.ultimo_cambio = self._cambio.get(enlace.identificador)
        servicios = self._probar_servicios(enlaces)
        self._incidentes.procesar(nodos_desde_muestras(self.inventario, muestras), enlaces, servicios)
        self._registrar_sondeo(marca, muestras)
        return self._publicar(muestras, marca, hay_muestras=True, enlaces=enlaces, servicios=servicios)

    def _registrar_sondeo(self, marca: str, muestras: dict[str, MuestraNodo]) -> None:
        """Una línea por ciclo, sin comunidad, para comprobar el sondeo real."""
        partes = []
        for nombre in sorted(muestras):
            muestra = muestras[nombre]
            if muestra.alcanzable:
                partes.append(f"{nombre}:{muestra.sys_name or '?'}")
            else:
                partes.append(f"{nombre}:sin-respuesta")
        ether3 = ""
        pe1 = muestras.get("pe1")
        if pe1 is not None and pe1.alcanzable and "ether3" in pe1.interfaces:
            iface = pe1.interfaces["ether3"]
            ether3 = (
                f" pe1.ether3 ifIndex={iface.indice} admin={iface.admin}"
                f" oper={iface.oper} estado={iface.estado}"
            )
        REGISTRO.info("Sondeo SNMP %s: %s%s", marca, " ".join(partes), ether3)

    def _consultar(self, nodo, marca: str) -> MuestraNodo:
        return self._snmp.consultar(nodo, self.inventario.interfaces_de(nodo.nombre), marca)

    def servicios(self) -> list:
        with self._candado:
            return list(self._servicios)

    def _probar_servicios(self, enlaces):
        from servicios import SERVICIOS, evaluar_servicios

        estados = {enlace.identificador: enlace.estado for enlace in enlaces}
        pings: dict[str, bool | None] = {}
        if self._sonda is None:
            pings = {servicio.identificador: None for servicio in SERVICIOS}
        else:
            futuros = {self._grupo.submit(self._sonda, servicio): servicio for servicio in SERVICIOS}
            for futuro in as_completed(futuros):
                servicio = futuros[futuro]
                try:
                    pings[servicio.identificador] = futuro.result()
                except Exception as exc:
                    REGISTRO.warning("Sin sonda de %s: %s", servicio.nombre, exc)
                    pings[servicio.identificador] = None
        return evaluar_servicios(estados, pings)

    def _publicar(self, muestras, marca: str, hay_muestras: bool, enlaces=None, servicios=None) -> Instantanea:
        if enlaces is None:
            enlaces = evaluar(self.inventario, muestras)
        instantanea = Instantanea(
            marca_tiempo=marca,
            nodos=muestras,
            enlaces={enlace.identificador: enlace for enlace in enlaces},
            general=_general(self.inventario, muestras, enlaces, hay_muestras, servicios or []),
        )
        with self._candado:
            self._servicios = list(servicios or [])
            self._actual = instantanea
        return instantanea

    def _bucle(self) -> None:
        while not self._parar.is_set():
            inicio = time.monotonic()
            try:
                self.ejecutar_ciclo()
            except Exception:
                REGISTRO.exception("El ciclo de sondeo falló")
            restante = self.intervalo - (time.monotonic() - inicio)
            if self._parar.wait(max(0.0, restante)):
                break

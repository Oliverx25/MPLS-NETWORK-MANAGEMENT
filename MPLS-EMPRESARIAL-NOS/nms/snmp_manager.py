"""Consulta SNMPv2c con la API v3arch de PySNMP 7.

Los OID van numéricos. Si ifHCInOctets/ifHCOutOctets no existen, se usan los
contadores de 32 bits y la muestra queda marcada. Un contador que retrocede
o un sysUpTime que baja anulan la tasa de ese intervalo: no se publica una
velocidad negativa ni se compensa el desbordamiento.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field

from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    EndOfMibView,
    NoSuchInstance,
    NoSuchObject,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    get_cmd,
    walk_cmd,
)

OID_SYS_DESCR = "1.3.6.1.2.1.1.1.0"
OID_SYS_UPTIME = "1.3.6.1.2.1.1.3.0"
OID_SYS_NAME = "1.3.6.1.2.1.1.5.0"
OID_IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
OID_IF_ADMIN = "1.3.6.1.2.1.2.2.1.7"
OID_IF_OPER = "1.3.6.1.2.1.2.2.1.8"
OID_IF_IN_OCTETS = "1.3.6.1.2.1.2.2.1.10"
OID_IF_IN_ERRORS = "1.3.6.1.2.1.2.2.1.14"
OID_IF_OUT_OCTETS = "1.3.6.1.2.1.2.2.1.16"
OID_IF_OUT_ERRORS = "1.3.6.1.2.1.2.2.1.20"
OID_IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
OID_IF_HC_IN = "1.3.6.1.2.1.31.1.1.1.6"
OID_IF_HC_OUT = "1.3.6.1.2.1.31.1.1.1.10"

REGISTRO = logging.getLogger("nms.snmp")
AUSENTES = (NoSuchObject, NoSuchInstance, EndOfMibView)
ENTEROS = {"Integer", "Integer32", "Counter32", "Counter64", "Gauge32", "TimeTicks", "Unsigned32"}
TEXTOS = {"OctetString", "DisplayString", "IpAddress"}


class ErrorAgente(RuntimeError):
    """El agente no contestó o rechazó la PDU."""


@dataclass
class LecturaContador:
    octetos_rx: int | None
    octetos_tx: int | None
    sys_uptime: int | None
    instante: float


@dataclass(frozen=True)
class Tasa:
    rx_bps: float | None
    tx_bps: float | None
    discontinuidad: bool


@dataclass
class MuestraInterfaz:
    indice: int
    nombre: str
    descripcion: str
    admin: int | None
    oper: int | None
    octetos_rx: int | None
    octetos_tx: int | None
    errores_rx: int | None
    errores_tx: int | None
    ancho_contador: int
    tasa_rx_bps: float | None = None
    tasa_tx_bps: float | None = None
    discontinuidad: bool = False
    estado: str = "UNKNOWN"


@dataclass
class MuestraNodo:
    nombre: str
    direccion: str | None
    alcanzable: bool
    error: str | None
    sys_name: str | None
    sys_descr: str | None
    sys_uptime: int | None
    instante: float
    marca_tiempo: str
    interfaces: dict[str, MuestraInterfaz] = field(default_factory=dict)
    ancho_contador: int = 64


def calcular_tasa(anterior: LecturaContador, actual: LecturaContador) -> Tasa:
    """Tasa por delta de octetos y de tiempo. None si no hay intervalo usable."""
    if (
        actual.sys_uptime is not None
        and anterior.sys_uptime is not None
        and actual.sys_uptime < anterior.sys_uptime
    ):
        return Tasa(None, None, True)
    delta_t = actual.instante - anterior.instante
    if delta_t <= 0:
        return Tasa(None, None, False)

    def una(antes: int | None, ahora: int | None) -> tuple[float | None, bool]:
        if antes is None or ahora is None:
            return None, False
        if ahora < antes:
            return None, True
        return (ahora - antes) * 8 / delta_t, False

    rx, corta_rx = una(anterior.octetos_rx, actual.octetos_rx)
    tx, corta_tx = una(anterior.octetos_tx, actual.octetos_tx)
    if corta_rx or corta_tx:
        return Tasa(None, None, True)
    return Tasa(rx, tx, False)


def muestra_inalcanzable(nombre: str, direccion: str | None, error: str, marca: str) -> MuestraNodo:
    return MuestraNodo(
        nombre=nombre,
        direccion=direccion,
        alcanzable=False,
        error=error,
        sys_name=None,
        sys_descr=None,
        sys_uptime=None,
        instante=time.monotonic(),
        marca_tiempo=marca,
        interfaces={},
        ancho_contador=64,
    )


def _sufijo(oid: str, prefijo: str) -> str | None:
    oid = oid.strip(".")
    prefijo = prefijo.strip(".")
    if oid.startswith(prefijo + "."):
        return oid[len(prefijo) + 1 :]
    return None


def _indice(oid: str, prefijo: str) -> int | None:
    sufijo = _sufijo(oid, prefijo)
    if sufijo and sufijo.isdigit():
        return int(sufijo)
    return None


def _bloques(oids: list[str], tamano: int):
    for inicio in range(0, len(oids), tamano):
        yield oids[inicio : inicio + tamano]


def _normalizar(valor):
    if valor is None or isinstance(valor, AUSENTES):
        return None
    nombre = type(valor).__name__
    if nombre in {"NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"}:
        return None
    if nombre in ENTEROS:
        return int(valor)
    if nombre in TEXTOS or hasattr(valor, "asOctets"):
        if nombre in ENTEROS:
            return int(valor)
        bruto = valor.asOctets() if hasattr(valor, "asOctets") else bytes(valor)
        if isinstance(bruto, bytes):
            return bruto.decode("utf-8", "replace")
    try:
        return int(valor)
    except (TypeError, ValueError):
        return str(valor)


def _texto_oid(identidad) -> str:
    if hasattr(identidad, "get_oid"):
        return ".".join(str(parte) for parte in identidad.get_oid())
    return str(identidad).strip(".")


class TransportePySnmp:
    """Una consulta síncrona por hilo, con su propio bucle asyncio y motor SNMP."""

    def consultar(
        self,
        direccion: str,
        puerto: int,
        comunidad: str,
        timeout: float,
        reintentos: int,
        oids: list[str],
        prefijos: list[str],
    ) -> dict[str, object]:
        try:
            return asyncio.run(
                self._consultar(direccion, puerto, comunidad, timeout, reintentos, oids, prefijos)
            )
        except ErrorAgente:
            raise
        except Exception as exc:
            raise ErrorAgente(self._mensaje(exc, comunidad)) from exc

    async def _consultar(
        self,
        direccion: str,
        puerto: int,
        comunidad: str,
        timeout: float,
        reintentos: int,
        oids: list[str],
        prefijos: list[str],
    ) -> dict[str, object]:
        motor = SnmpEngine()
        try:
            transporte = await UdpTransportTarget.create(
                (direccion, int(puerto)),
                timeout=float(timeout),
                retries=int(reintentos),
            )
            auth = CommunityData(comunidad, mpModel=1)
            contexto = ContextData()
            resultado: dict[str, object] = {}
            for bloque in _bloques(oids, 12):
                error_indication, error_status, _error_index, var_binds = await get_cmd(
                    motor,
                    auth,
                    transporte,
                    contexto,
                    *[ObjectType(ObjectIdentity(oid)) for oid in bloque],
                    lookupMib=False,
                )
                self._exigir(error_indication, error_status, comunidad)
                for var_bind in var_binds:
                    resultado[_texto_oid(var_bind[0])] = _normalizar(var_bind[1])
            for prefijo in prefijos:
                async for error_indication, error_status, _error_index, var_binds in walk_cmd(
                    motor,
                    auth,
                    transporte,
                    contexto,
                    ObjectType(ObjectIdentity(prefijo)),
                    lexicographicMode=False,
                    lookupMib=False,
                ):
                    self._exigir(error_indication, error_status, comunidad)
                    for var_bind in var_binds:
                        resultado[_texto_oid(var_bind[0])] = _normalizar(var_bind[1])
            return resultado
        finally:
            try:
                motor.close_dispatcher()
            except Exception:
                pass

    def _exigir(self, error_indication, error_status, comunidad: str) -> None:
        if error_indication:
            raise ErrorAgente(self._mensaje(error_indication, comunidad))
        if error_status:
            raise ErrorAgente(self._mensaje(error_status, comunidad))

    @staticmethod
    def _mensaje(error, comunidad: str) -> str:
        texto = str(error)
        if comunidad:
            texto = texto.replace(comunidad, "***")
        return texto


@dataclass
class _CacheIndices:
    mapa: dict[str, int]
    momento: float


class GestorSnmp:
    def __init__(
        self,
        comunidad: str,
        puerto: int = 161,
        timeout: float = 2,
        reintentos: int = 1,
        cache_segundos: float = 60,
        transporte=None,
    ) -> None:
        self.comunidad = comunidad
        self.puerto = puerto
        self.timeout = timeout
        self.reintentos = reintentos
        self.cache_segundos = cache_segundos
        self.transporte = transporte or TransportePySnmp()
        self._candado = threading.Lock()
        self._cache: dict[str, _CacheIndices] = {}
        self._ultimo_bueno: dict[str, MuestraNodo] = {}

    def consultar(self, nodo, interfaces_esperadas: list[str] | None = None, marca: str = "") -> MuestraNodo:
        from database import ahora_iso

        marca = marca or ahora_iso()
        if not nodo.direccion_gestion:
            return muestra_inalcanzable(nodo.nombre, None, "sin dirección de gestión", marca)
        try:
            escalares = self._pedir(nodo.direccion_gestion, [OID_SYS_DESCR, OID_SYS_UPTIME, OID_SYS_NAME], [])
            indices = self._indices(nodo, interfaces_esperadas or [])
            datos, ancho = self._contadores(nodo.direccion_gestion, list(indices.values()))
        except ErrorAgente as exc:
            REGISTRO.warning("SNMP sin respuesta de %s: %s", nodo.nombre, exc)
            return muestra_inalcanzable(nodo.nombre, nodo.direccion_gestion, str(exc), marca)

        interfaces: dict[str, MuestraInterfaz] = {}
        algun_32 = ancho == 32
        for nombre, indice in indices.items():
            hc_rx = _entero(datos.get(f"{OID_IF_HC_IN}.{indice}"))
            hc_tx = _entero(datos.get(f"{OID_IF_HC_OUT}.{indice}"))
            c32_rx = _entero(datos.get(f"{OID_IF_IN_OCTETS}.{indice}"))
            c32_tx = _entero(datos.get(f"{OID_IF_OUT_OCTETS}.{indice}"))
            if hc_rx is None and hc_tx is None:
                octetos_rx, octetos_tx, ancho_if = c32_rx, c32_tx, 32
                algun_32 = True
            else:
                octetos_rx, octetos_tx, ancho_if = hc_rx, hc_tx, 64
            interfaces[nombre] = MuestraInterfaz(
                indice=indice,
                nombre=nombre,
                descripcion=str(datos.get(f"{OID_IF_DESCR}.{indice}") or nombre),
                admin=_entero(datos.get(f"{OID_IF_ADMIN}.{indice}")),
                oper=_entero(datos.get(f"{OID_IF_OPER}.{indice}")),
                octetos_rx=octetos_rx,
                octetos_tx=octetos_tx,
                errores_rx=_entero(datos.get(f"{OID_IF_IN_ERRORS}.{indice}")),
                errores_tx=_entero(datos.get(f"{OID_IF_OUT_ERRORS}.{indice}")),
                ancho_contador=ancho_if,
            )
        sys_uptime = _entero(escalares.get(OID_SYS_UPTIME))
        sys_name = escalares.get(OID_SYS_NAME)
        sys_descr = escalares.get(OID_SYS_DESCR)
        muestra = MuestraNodo(
            nombre=nodo.nombre,
            direccion=nodo.direccion_gestion,
            alcanzable=True,
            error=None,
            sys_name=str(sys_name) if isinstance(sys_name, str) else None,
            sys_descr=str(sys_descr)[:240] if isinstance(sys_descr, str) else None,
            sys_uptime=sys_uptime,
            instante=time.monotonic(),
            marca_tiempo=marca,
            interfaces=interfaces,
            ancho_contador=32 if algun_32 else 64,
        )
        self._aplicar_tasas(muestra)
        return muestra

    def _aplicar_tasas(self, muestra: MuestraNodo) -> None:
        with self._candado:
            previo = self._ultimo_bueno.get(muestra.nombre)
            self._ultimo_bueno[muestra.nombre] = muestra
        if previo is None:
            return
        for nombre, iface in muestra.interfaces.items():
            anterior = previo.interfaces.get(nombre)
            if anterior is None:
                continue
            tasa = calcular_tasa(
                LecturaContador(anterior.octetos_rx, anterior.octetos_tx, previo.sys_uptime, previo.instante),
                LecturaContador(iface.octetos_rx, iface.octetos_tx, muestra.sys_uptime, muestra.instante),
            )
            iface.tasa_rx_bps = tasa.rx_bps
            iface.tasa_tx_bps = tasa.tx_bps
            iface.discontinuidad = tasa.discontinuidad

    def _indices(self, nodo, esperadas: list[str]) -> dict[str, int]:
        with self._candado:
            cache = self._cache.get(nodo.direccion_gestion)
            fresco = cache is not None and (time.monotonic() - cache.momento) < self.cache_segundos
            mapa = dict(cache.mapa) if fresco else None
        if mapa is not None and _cubre(mapa, esperadas):
            return mapa
        datos = self._pedir(nodo.direccion_gestion, [], [OID_IF_NAME, OID_IF_DESCR])
        por_nombre: dict[int, str] = {}
        por_descr: dict[int, str] = {}
        for oid, valor in datos.items():
            if not isinstance(valor, str) or not valor.strip():
                continue
            indice_nombre = _indice(oid, OID_IF_NAME)
            indice_descr = _indice(oid, OID_IF_DESCR)
            if indice_nombre is not None:
                por_nombre[indice_nombre] = valor.strip()
            elif indice_descr is not None:
                por_descr[indice_descr] = valor.strip()
        mapa = {}
        for indice, nombre in por_nombre.items():
            mapa.setdefault(nombre, indice)
        for indice, nombre in por_descr.items():
            mapa.setdefault(nombre, indice)
        for nombre, indice in list(mapa.items()):
            mapa.setdefault(nombre.lower(), indice)
        if mapa:
            with self._candado:
                self._cache[nodo.direccion_gestion] = _CacheIndices(dict(mapa), time.monotonic())
        return mapa

    def _contadores(self, direccion: str, indices: list[int]) -> tuple[dict, int]:
        if not indices:
            return {}, 64
        oids64 = []
        for indice in indices:
            oids64.extend(
                [
                    f"{OID_IF_ADMIN}.{indice}",
                    f"{OID_IF_OPER}.{indice}",
                    f"{OID_IF_IN_ERRORS}.{indice}",
                    f"{OID_IF_OUT_ERRORS}.{indice}",
                    f"{OID_IF_HC_IN}.{indice}",
                    f"{OID_IF_HC_OUT}.{indice}",
                    f"{OID_IF_DESCR}.{indice}",
                ]
            )
        try:
            datos = self._pedir(direccion, oids64, [])
        except ErrorAgente:
            return self._pedir(direccion, _oids_32(indices), []), 32
        if _sin_contadores_64(datos, indices):
            datos32 = self._pedir(direccion, _oids_32(indices), [])
            datos.update(datos32)
            return datos, 32
        faltan = [
            indice
            for indice in indices
            if datos.get(f"{OID_IF_HC_IN}.{indice}") is None and datos.get(f"{OID_IF_HC_OUT}.{indice}") is None
        ]
        if faltan:
            datos.update(self._pedir(direccion, _oids_octetos_32(faltan), []))
        return datos, 64

    def _pedir(self, direccion: str, oids: list[str], prefijos: list[str]) -> dict:
        if not oids and not prefijos:
            return {}
        return self.transporte.consultar(
            direccion,
            self.puerto,
            self.comunidad,
            self.timeout,
            self.reintentos,
            oids,
            prefijos,
        )


def _oids_32(indices: list[int]) -> list[str]:
    oids = []
    for indice in indices:
        oids.extend(
            [
                f"{OID_IF_ADMIN}.{indice}",
                f"{OID_IF_OPER}.{indice}",
                f"{OID_IF_IN_ERRORS}.{indice}",
                f"{OID_IF_OUT_ERRORS}.{indice}",
                f"{OID_IF_IN_OCTETS}.{indice}",
                f"{OID_IF_OUT_OCTETS}.{indice}",
                f"{OID_IF_DESCR}.{indice}",
            ]
        )
    return oids


def _oids_octetos_32(indices: list[int]) -> list[str]:
    oids = []
    for indice in indices:
        oids.extend([f"{OID_IF_IN_OCTETS}.{indice}", f"{OID_IF_OUT_OCTETS}.{indice}"])
    return oids


def _sin_contadores_64(datos: dict, indices: list[int]) -> bool:
    return all(
        datos.get(f"{OID_IF_HC_IN}.{indice}") is None and datos.get(f"{OID_IF_HC_OUT}.{indice}") is None
        for indice in indices
    )


def _entero(valor) -> int | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, str) and valor.isdigit():
        return int(valor)
    return None


def _cubre(mapa: dict[str, int], esperadas: list[str]) -> bool:
    for nombre in esperadas:
        if nombre not in mapa and nombre.lower() not in mapa:
            return False
    return True

"""Confirmación, deduplicación y ciclo de vida de incidentes.

La primera lectura no avisa por sí sola: hace falta el umbral de muestras
consecutivas. Así el salto inicial unknown → estado no abre incidente hasta
que el fallo sigue ahí después de la ventana. Hay un incidente por enlace,
no uno por extremo. Si el aviso falla, la fila sigue existiendo.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime

from database import BaseDatos, ahora_iso
from link_monitor import FALLAS_ENLACE, EnlaceObservado
from notifier import formatear_mensaje
from snmp_manager import MuestraNodo


def formato_duracion(segundos: float | None) -> str:
    """Duración de la bitácora. WhatsApp usa otra presentación."""
    if segundos is None:
        return "en curso"
    total = max(0, int(segundos))
    minutos, resto = divmod(total, 60)
    horas, minutos = divmod(minutos, 60)
    if horas:
        return f"{horas} h {minutos} min {resto} s"
    if minutos:
        return f"{minutos} min {resto} s"
    return f"{resto} s"


@dataclass
class NodoObservado:
    nombre: str
    tiene_snmp: bool
    alcanzable: bool | None


@dataclass
class _Seguimiento:
    muestras_fallo: int = 0
    muestras_ok: int = 0
    incidente_id: int | None = None


class GestorIncidentes:
    def __init__(self, base: BaseDatos, notificador, umbral: int) -> None:
        self._base = base
        self._notificador = notificador
        self.umbral = max(1, umbral)
        self._candado = threading.Lock()
        self._seguimientos: dict[str, _Seguimiento] = {}
        for fila in base.abiertos():
            self._seguimientos[fila["clave"]] = _Seguimiento(
                muestras_fallo=self.umbral,
                incidente_id=fila["id"],
            )
        self._reintentar_pendientes()

    def procesar(self, nodos: list[NodoObservado], enlaces: list[EnlaceObservado], servicios=None) -> None:
        with self._candado:
            vistos: set[str] = set()
            for nodo in nodos:
                if not nodo.tiene_snmp or nodo.alcanzable is None:
                    continue
                clave = f"dispositivo:{nodo.nombre}"
                if clave in vistos:
                    continue
                vistos.add(clave)
                self._seguir(
                    clave,
                    es_fallo=not nodo.alcanzable,
                    campos={
                        "tipo": "dispositivo",
                        "severidad": "critica",
                        "dispositivo": nodo.nombre,
                        "interfaz": None,
                        "enlace": None,
                        "estado_observado": "UNREACHABLE" if not nodo.alcanzable else "UP",
                        "detalle": f"{nodo.nombre} no responde a SNMP" if not nodo.alcanzable else "",
                    },
                )
            for enlace in enlaces:
                if not enlace.vigilado or enlace.identificador in vistos:
                    continue
                vistos.add(enlace.identificador)
                es_fallo = enlace.estado in FALLAS_ENLACE
                self._seguir(
                    f"enlace:{enlace.identificador}",
                    es_fallo=es_fallo,
                    campos={
                        "tipo": "admin_down" if enlace.estado == "ADMIN_DOWN" else "enlace",
                        "severidad": "advertencia" if enlace.estado in {"ADMIN_DOWN", "DEGRADED"} else "critica",
                        "dispositivo": _dispositivos(enlace),
                        "interfaz": _interfaces(enlace),
                        "enlace": enlace.identificador,
                        "estado_observado": enlace.estado,
                        "detalle": _detalle(enlace),
                    },
                )
            for servicio in servicios or []:
                self._seguir(
                    f"servicio:{servicio.identificador}",
                    es_fallo=servicio.cortado,
                    campos={
                        "tipo": "servicio",
                        "severidad": "critica",
                        "dispositivo": servicio.nombre,
                        "interfaz": None,
                        "enlace": None,
                        "estado_observado": "SIN_COMUNICACION" if servicio.cortado else "UP",
                        "detalle": servicio.detalle,
                    },
                )

    def listar(self, estado: str | None = None, dispositivo: str | None = None) -> list[dict]:
        filas = self._base.listar(None if not estado or estado == "todos" else estado)
        if dispositivo and dispositivo != "todos":
            filas = [fila for fila in filas if _coincide(fila, dispositivo)]
        for fila in filas:
            if fila["estado"] == "abierto" and fila.get("inicio"):
                inicio = datetime.fromisoformat(fila["inicio"])
                fin = datetime.now(inicio.tzinfo)
                fila["duracion_segundos"] = (fin - inicio).total_seconds()
        return filas

    def contar_abiertos(self) -> int:
        return self._base.contar_abiertos()

    def _seguir(self, clave: str, es_fallo: bool, campos: dict) -> None:
        seguimiento = self._seguimientos.setdefault(clave, _Seguimiento())
        if es_fallo:
            seguimiento.muestras_fallo += 1
            seguimiento.muestras_ok = 0
            if seguimiento.incidente_id is None and seguimiento.muestras_fallo >= self.umbral:
                self._abrir(seguimiento, clave, campos)
        else:
            seguimiento.muestras_ok += 1
            seguimiento.muestras_fallo = 0
            if seguimiento.incidente_id is not None and seguimiento.muestras_ok >= self.umbral:
                self._recuperar(seguimiento, campos)

    def _abrir(self, seguimiento: _Seguimiento, clave: str, campos: dict) -> None:
        marca = ahora_iso()
        ident = self._base.insertar_incidente({**campos, "clave": clave, "inicio": marca})
        seguimiento.incidente_id = ident
        self._avisar(ident, "deteccion", campos, marca, None)

    def _recuperar(self, seguimiento: _Seguimiento, campos: dict) -> None:
        ident = seguimiento.incidente_id
        fila = self._base.obtener(ident) if ident is not None else None
        marca = ahora_iso()
        duracion = None
        if fila and fila.get("inicio"):
            inicio = datetime.fromisoformat(fila["inicio"])
            duracion = (datetime.fromisoformat(marca) - inicio).total_seconds()
        if ident is not None:
            self._base.marcar_recuperado(ident, marca, duracion or 0)
            aviso = {
                **campos,
                "estado_observado": "recuperado",
                "estado_operativo": campos.get("estado_observado"),
                "inicio": (fila or {}).get("inicio"),
                "severidad": (fila or {}).get("severidad") or campos.get("severidad"),
                "tipo": (fila or {}).get("tipo") or campos.get("tipo"),
                "dispositivo": (fila or {}).get("dispositivo") or campos.get("dispositivo"),
                "interfaz": (fila or {}).get("interfaz") or campos.get("interfaz"),
                "enlace": (fila or {}).get("enlace") or campos.get("enlace"),
            }
            self._avisar(ident, "recuperacion", aviso, marca, duracion)
        seguimiento.incidente_id = None
        seguimiento.muestras_ok = 0
        seguimiento.muestras_fallo = 0

    def _avisar(self, ident: int, fase: str, campos: dict, marca: str, duracion: float | None) -> None:
        texto = formatear_mensaje(
            fase=fase,
            identificador=ident,
            dispositivo=campos.get("dispositivo"),
            interfaz=campos.get("interfaz"),
            enlace=campos.get("enlace"),
            estado=campos.get("estado_observado") or "",
            marca_tiempo=marca,
            inicio=campos.get("inicio") if fase == "recuperacion" else None,
            duracion_segundos=duracion if fase == "recuperacion" else None,
            estado_operativo=campos.get("estado_operativo") if fase == "recuperacion" else None,
            severidad=campos.get("severidad"),
            tipo=campos.get("tipo"),
        )
        from notifier import ResultadoAviso

        try:
            resultado = self._notificador.enviar(texto)
        except Exception as exc:
            resultado = ResultadoAviso(False, None, "fallo", str(exc), "fallo")
        self._base.registrar_aviso(ident, fase, texto, resultado)

    def _reintentar_pendientes(self) -> None:
        for fila in self._base.pendientes_de_aviso():
            self._avisar(
                fila["id"],
                "deteccion",
                {
                    "dispositivo": fila.get("dispositivo"),
                    "interfaz": fila.get("interfaz"),
                    "enlace": fila.get("enlace"),
                    "estado_observado": fila.get("estado_observado"),
                    "severidad": fila.get("severidad"),
                    "tipo": fila.get("tipo"),
                },
                fila.get("inicio") or ahora_iso(),
                None,
            )


def _dispositivos(enlace: EnlaceObservado) -> str:
    nombres = []
    for extremo in (enlace.extremo_a, enlace.extremo_b):
        if extremo.tiene_snmp and extremo.nodo not in nombres:
            nombres.append(extremo.nodo)
    return ", ".join(nombres)


def _interfaces(enlace: EnlaceObservado) -> str:
    afectadas = [
        f"{extremo.nodo}:{extremo.interfaz}"
        for extremo in (enlace.extremo_a, enlace.extremo_b)
        if extremo.estado in FALLAS_ENLACE
    ]
    if not afectadas:
        afectadas = [
            f"{enlace.extremo_a.nodo}:{enlace.extremo_a.interfaz}",
            f"{enlace.extremo_b.nodo}:{enlace.extremo_b.interfaz}",
        ]
    return ", ".join(afectadas)


def _detalle(enlace: EnlaceObservado) -> str:
    return (
        f"{enlace.extremo_a.nodo}:{enlace.extremo_a.interfaz}={enlace.extremo_a.estado}; "
        f"{enlace.extremo_b.nodo}:{enlace.extremo_b.interfaz}={enlace.extremo_b.estado}; "
        f"alcance={enlace.alcance}"
    )


def _coincide(fila: dict, dispositivo: str) -> bool:
    texto = " ".join(
        parte
        for parte in (fila.get("dispositivo") or "", fila.get("enlace") or "", fila.get("interfaz") or "")
        if parte
    )
    tokens = {
        trozo.strip()
        for trozo in texto.replace(",", " ").replace(":", " ").replace("--", " ").split()
        if trozo.strip()
    }
    return dispositivo in tokens or dispositivo == fila.get("dispositivo")


def nodos_desde_muestras(inventario, muestras: dict[str, MuestraNodo]) -> list[NodoObservado]:
    observados = []
    for nodo in inventario.nodos.values():
        if not nodo.admite_snmp:
            observados.append(NodoObservado(nodo.nombre, False, None))
            continue
        muestra = muestras.get(nodo.nombre)
        if muestra is None:
            observados.append(NodoObservado(nodo.nombre, True, None))
        else:
            observados.append(NodoObservado(nodo.nombre, True, muestra.alcanzable))
    return observados

"""SQLite de incidentes.

La abre el gestor de incidentes. Guarda inicio, recuperación, duración y
el resultado del aviso. Si el proveedor no contesta, la fila del incidente
sigue aquí: el registro no espera a que el mensaje salga. El campo sid
guarda el identificador devuelto (el wamid, si Meta aceptó la solicitud).
Un HTTP 200 de Meta no marca entregado: solo indica que la solicitud
fue aceptada.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


def ahora_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class BaseDatos:
    def __init__(self, ruta: Path | str) -> None:
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self._candado = threading.Lock()
        self._conexion = sqlite3.connect(self.ruta, check_same_thread=False)
        self._conexion.row_factory = sqlite3.Row
        self._conexion.execute("PRAGMA journal_mode=WAL")
        self._crear()

    def _crear(self) -> None:
        self._conexion.executescript(
            """
            CREATE TABLE IF NOT EXISTS incidentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                clave TEXT NOT NULL,
                tipo TEXT NOT NULL,
                severidad TEXT NOT NULL,
                estado TEXT NOT NULL,
                dispositivo TEXT,
                interfaz TEXT,
                enlace TEXT,
                estado_observado TEXT NOT NULL,
                detalle TEXT,
                inicio TEXT NOT NULL,
                recuperacion TEXT,
                duracion_segundos REAL,
                notificacion_deteccion TEXT NOT NULL DEFAULT 'pendiente',
                notificacion_recuperacion TEXT,
                sid_deteccion TEXT,
                sid_recuperacion TEXT,
                estado_solicitud_deteccion TEXT,
                estado_solicitud_recuperacion TEXT,
                entregado_deteccion INTEGER NOT NULL DEFAULT 0,
                entregado_recuperacion INTEGER NOT NULL DEFAULT 0,
                error_notificacion TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS incidentes_abiertos_clave
                ON incidentes(clave) WHERE estado = 'abierto';
            CREATE TABLE IF NOT EXISTS avisos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incidente_id INTEGER NOT NULL,
                fase TEXT NOT NULL,
                texto TEXT,
                sid TEXT,
                estado_solicitud TEXT,
                entregado INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                creado TEXT NOT NULL
            );
            """
        )
        self._conexion.commit()

    def insertar_incidente(self, campos: dict) -> int:
        with self._candado:
            cursor = self._conexion.execute(
                """
                INSERT INTO incidentes (
                    clave, tipo, severidad, estado, dispositivo, interfaz, enlace,
                    estado_observado, detalle, inicio, notificacion_deteccion
                ) VALUES (?, ?, ?, 'abierto', ?, ?, ?, ?, ?, ?, 'pendiente')
                """,
                (
                    campos["clave"],
                    campos["tipo"],
                    campos["severidad"],
                    campos.get("dispositivo"),
                    campos.get("interfaz"),
                    campos.get("enlace"),
                    campos["estado_observado"],
                    campos.get("detalle"),
                    campos["inicio"],
                ),
            )
            self._conexion.commit()
            return int(cursor.lastrowid)

    def registrar_aviso(self, incidente_id: int, fase: str, texto: str, resultado) -> None:
        columna = "deteccion" if fase == "deteccion" else "recuperacion"
        with self._candado:
            self._conexion.execute(
                f"""
                UPDATE incidentes SET
                    notificacion_{columna} = ?,
                    sid_{columna} = ?,
                    estado_solicitud_{columna} = ?,
                    entregado_{columna} = ?,
                    error_notificacion = ?
                WHERE id = ?
                """,
                (
                    resultado.clasificacion,
                    resultado.sid,
                    resultado.estado_solicitud,
                    1 if resultado.entregado else 0,
                    resultado.error,
                    incidente_id,
                ),
            )
            self._conexion.execute(
                """
                INSERT INTO avisos (
                    incidente_id, fase, texto, sid, estado_solicitud, entregado, error, creado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    incidente_id,
                    fase,
                    texto,
                    resultado.sid,
                    resultado.estado_solicitud,
                    1 if resultado.entregado else 0,
                    resultado.error,
                    ahora_iso(),
                ),
            )
            self._conexion.commit()

    def marcar_recuperado(self, incidente_id: int, cuando: str, duracion: float) -> None:
        with self._candado:
            self._conexion.execute(
                """
                UPDATE incidentes
                SET estado = 'recuperado', recuperacion = ?, duracion_segundos = ?
                WHERE id = ? AND estado = 'abierto'
                """,
                (cuando, duracion, incidente_id),
            )
            self._conexion.commit()

    def abiertos(self) -> list[dict]:
        with self._candado:
            filas = self._conexion.execute(
                "SELECT * FROM incidentes WHERE estado = 'abierto' ORDER BY id"
            ).fetchall()
        return [dict(fila) for fila in filas]

    def pendientes_de_aviso(self) -> list[dict]:
        with self._candado:
            filas = self._conexion.execute(
                """
                SELECT * FROM incidentes
                WHERE estado = 'abierto'
                  AND notificacion_deteccion = 'pendiente'
                  AND sid_deteccion IS NULL
                """
            ).fetchall()
        return [dict(fila) for fila in filas]

    def obtener(self, incidente_id: int) -> dict | None:
        with self._candado:
            fila = self._conexion.execute(
                "SELECT * FROM incidentes WHERE id = ?", (incidente_id,)
            ).fetchone()
        return dict(fila) if fila else None

    def listar(self, estado: str | None = None) -> list[dict]:
        consulta = "SELECT * FROM incidentes"
        parametros: tuple = ()
        if estado and estado != "todos":
            consulta += " WHERE estado = ?"
            parametros = (estado,)
        consulta += " ORDER BY CASE estado WHEN 'abierto' THEN 0 ELSE 1 END, inicio DESC, id DESC"
        with self._candado:
            filas = self._conexion.execute(consulta, parametros).fetchall()
        return [dict(fila) for fila in filas]

    def contar_abiertos(self) -> int:
        with self._candado:
            fila = self._conexion.execute(
                "SELECT COUNT(*) AS n FROM incidentes WHERE estado = 'abierto'"
            ).fetchone()
        return int(fila["n"])

    def avisos_de(self, incidente_id: int) -> list[dict]:
        with self._candado:
            filas = self._conexion.execute(
                "SELECT * FROM avisos WHERE incidente_id = ? ORDER BY id", (incidente_id,)
            ).fetchall()
        return [dict(fila) for fila in filas]

    def cerrar(self) -> None:
        with self._candado:
            self._conexion.close()

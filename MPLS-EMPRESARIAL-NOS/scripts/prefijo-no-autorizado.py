#!/usr/bin/env python3
"""Anuncia 10.99.99.0/24 desde CE1 y comprueba que PE1 no lo instala.

La regla y la ruta de prueba se retiran al terminar, también si la
comprobación falla.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import base64

AUTH = "Basic " + base64.b64encode(b"admin:admin").decode()
CE = "172.20.22.21"
PE = "172.20.22.11"


def ros(ip: str, ruta: str, metodo: str = "GET", cuerpo: dict | None = None):
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    solicitud = urllib.request.Request(
        f"http://{ip}{ruta}",
        data=datos,
        method=metodo,
        headers={"Authorization": AUTH, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(solicitud, timeout=15) as respuesta:
            bruto = respuesta.read()
            return json.loads(bruto) if bruto else None
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode(errors="replace")
        raise SystemExit(f"{metodo} {ruta} -> {exc.code} {detalle}") from exc


def regla_hacia_pe() -> str:
    for fila in ros(CE, "/rest/routing/filter/rule"):
        if fila.get("chain") == "hacia-pe" and "reject" in str(fila.get("rule")):
            return str(fila[".id"])
    raise SystemExit("CE1 no tiene la regla de rechazo hacia el PE")


def instalada_en_pe() -> bool:
    """Una ruta filtrada sigue en el RIB de BGP, pero no entra en la FIB."""
    for fila in ros(PE, "/rest/ip/route"):
        if fila.get("dst-address") == "10.99.99.0/24" and str(fila.get("routing-table") or "main") in (
            "CUST",
            "main",
        ):
            return True
    return False


def vista_filtrada() -> str:
    for fila in ros(PE, "/rest/routing/route"):
        if fila.get("dst-address") == "10.99.99.0/24" and fila.get("routing-table") == "CUST":
            return f"filtered={fila.get('filtered')} contribution={fila.get('contribution')}"
    return "sin entrada en el RIB"


def main() -> None:
    ident_regla = None
    ident_ruta = None
    try:
        antes = regla_hacia_pe()
        creada = ros(
            CE,
            "/rest/routing/filter/rule/add",
            "POST",
            {
                "chain": "hacia-pe",
                "rule": "if (dst==10.99.99.0/24) {accept}",
                "place-before": antes,
            },
        )
        ident_regla = str(creada["ret"])
        ruta = ros(
            CE,
            "/rest/ip/route/add",
            "POST",
            {"dst-address": "10.99.99.0/24", "blackhole": "yes", "comment": "ensayo-temporal"},
        )
        ident_ruta = str(ruta["ret"])
        time.sleep(8)
        if instalada_en_pe():
            print("FALLO: PE1 instaló 10.99.99.0/24 en la FIB de CUST")
            sys.exit(1)
        print(f"PE1 no instaló 10.99.99.0/24 en la FIB; RIB {vista_filtrada()}")
    finally:
        if ident_ruta:
            ros(CE, "/rest/ip/route/remove", "POST", {".id": ident_ruta})
        if ident_regla:
            ros(CE, "/rest/routing/filter/rule/remove", "POST", {".id": ident_regla})
        queda = any(
            fila.get("dst-address") == "10.99.99.0/24"
            for fila in ros(CE, "/rest/ip/route")
        )
        print("ruta de ensayo retirada" if not queda else "AVISO: la ruta de ensayo sigue en CE1")


if __name__ == "__main__":
    main()

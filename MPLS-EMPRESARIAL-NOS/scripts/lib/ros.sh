# Consulta REST de RouterOS. La clave sale de ROS_CLAVE y no se imprime.
# Uso: ros GET 172.20.22.11 /rest/interface
#      ros POST 172.20.22.11 /rest/interface/set '{"numbers":"ether3","disabled":"true"}'

ros() {
  python3 - "$1" "$2" "$3" "${4:-}" << 'PY'
import base64
import json
import os
import sys
import urllib.error
import urllib.request

metodo, ip, ruta, cuerpo = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
usuario = os.environ.get("ROS_USUARIO", "admin")
clave = os.environ.get("ROS_CLAVE", "admin")
token = base64.b64encode(f"{usuario}:{clave}".encode()).decode()
datos = cuerpo.encode() if cuerpo else None
solicitud = urllib.request.Request(
    f"http://{ip}{ruta}",
    data=datos,
    method=metodo,
    headers={
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
    },
)
try:
    with urllib.request.urlopen(solicitud, timeout=20) as respuesta:
        sys.stdout.buffer.write(respuesta.read())
except urllib.error.HTTPError as exc:
    detalle = exc.read().decode(errors="replace")
    print(f"REST {metodo} {ip}{ruta} -> {exc.code} {detalle}", file=sys.stderr)
    sys.exit(1)
PY
}

#!/bin/bash
# Baja o sube un puerto o un enlace del laboratorio y lo deja así.
# No restaura al salir y no toca ether1 (gestión).
# La comunidad SNMP es de solo lectura: el cambio va por la API REST del CHR.
#
#   bash scripts/enlace.sh lista
#   bash scripts/enlace.sh bajar pe1 ether3
#   bash scripts/enlace.sh subir pe1 ether3
#   bash scripts/enlace.sh bajar p:ether2--pe1:ether3
#   bash scripts/enlace.sh subir p:ether2--pe1:ether3
set -euo pipefail

cd "$(dirname "$0")/.."
export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$(pwd)/nms"
exec python3 -m control_enlace "$@"

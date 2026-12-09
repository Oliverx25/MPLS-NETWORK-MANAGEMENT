#!/bin/bash
# Simulaciones que no dejan el puerto en admin.
#   bash scripts/simular.sh snmp-off pe1
#   bash scripts/simular.sh snmp-on pe1
#   bash scripts/simular.sh cortar a
#   bash scripts/simular.sh restaurar a
set -euo pipefail

cd "$(dirname "$0")/.."
export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$(pwd)/nms"
exec python3 -m simulacion "$@"

#!/bin/bash
# Comprueba herramientas e imágenes de mpls-nos. No para ni borra contenedores.
set -euo pipefail

cd "$(dirname "$0")/.."

fallos=0
ok() { echo "ok    $1"; }
falta() { echo "FALTA $1" >&2; fallos=1; }

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  ok "docker"
else
  falta "docker (hace falta el socket)"
fi

if command -v containerlab >/dev/null 2>&1; then
  ok "containerlab $(containerlab version | awk '/version:/{print $2; exit}')"
else
  falta "containerlab"
fi

if command -v python3 >/dev/null 2>&1; then
  ok "python3 $(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
else
  falta "python3"
fi

command -v curl >/dev/null 2>&1 && ok "curl" || falta "curl"

if docker image inspect mikrotik/chr:7.24.5 >/dev/null 2>&1; then
  ok "imagen mikrotik/chr:7.24.5"
else
  falta "imagen mikrotik/chr:7.24.5"
fi

if docker image inspect python:3.12-alpine >/dev/null 2>&1; then
  ok "imagen python:3.12-alpine"
else
  falta "imagen python:3.12-alpine"
fi

[ -f mpls-nos.clab.yml ] && ok "mpls-nos.clab.yml" || falta "mpls-nos.clab.yml"
[ -f observabilidad/compose.yml ] && ok "observabilidad/compose.yml" || falta "observabilidad/compose.yml"
[ -f nms/compose.yml ] && ok "nms/compose.yml" || falta "nms/compose.yml"
[ -f nms/Dockerfile ] && ok "nms/Dockerfile" || falta "nms/Dockerfile"
[ -f nms/requirements.txt ] && ok "nms/requirements.txt" || falta "nms/requirements.txt"

if command -v snmpget >/dev/null 2>&1 && command -v snmpwalk >/dev/null 2>&1; then
  ok "snmpget y snmpwalk en el anfitrión"
else
  echo "aviso snmpget/snmpwalk no están en el anfitrión. sudo apt pide contraseña en esta máquina."
  echo "aviso las pruebas SNMP usan un contenedor efímero con Net-SNMP y --network host."
fi

command -v tcpdump >/dev/null 2>&1 && ok "tcpdump" || echo "aviso sin tcpdump en el anfitrión"
command -v nsenter >/dev/null 2>&1 && ok "nsenter" || echo "aviso sin nsenter"

empresa="$(docker ps --filter name=clab-mpls-empresa- --format '{{.Names}}' | wc -l)"
echo "info  contenedores clab-mpls-empresa en marcha: ${empresa}. Este script no los toca."

python3 tests/infra/test_fragmentos_rsc.py

if [ "$fallos" -ne 0 ]; then
  exit 1
fi
echo "prerrequisitos listos"

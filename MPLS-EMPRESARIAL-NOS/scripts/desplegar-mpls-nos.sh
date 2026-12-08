#!/bin/bash
# Despliega mpls-nos desde este repositorio, vuelve a subir la observabilidad
# y arranca el NMS con nms/compose.yml. No reescribe ese compose.
# Un .rsc nuevo solo entra si el CHR arranca de cero. Si el laboratorio ya
# está vivo con otra configuración, primero hay que ejecutar destruir-mpls-nos.sh.
set -euo pipefail

cd "$(dirname "$0")/.."
RAIZ="$(pwd)"
TOPO="${RAIZ}/mpls-nos.clab.yml"

if docker inspect clab-mpls-nos-pe1 >/dev/null 2>&1; then
  vivo="$(docker inspect clab-mpls-nos-pe1 --format '{{index .Config.Labels "clab-topo-file"}}')"
  if [ "$vivo" != "$TOPO" ]; then
    echo "El laboratorio vivo pertenece a ${vivo}." >&2
    echo "Ejecuta scripts/destruir-mpls-nos.sh antes de desplegar este árbol." >&2
    exit 1
  fi
fi

echo "containerlab deploy -t ${TOPO}"
containerlab deploy -t "$TOPO"

nodos=(pe1 p pe2 p2 ce1 ce2 ce-b1 ce-b2)
limite=1500
inicio=$(date +%s)
while true; do
  pendiente=0
  for n in "${nodos[@]}"; do
    logs="$(docker logs "clab-mpls-nos-${n}" 2>&1 || true)"
    if printf '%s\n' "$logs" | grep -q 'startup config import FAILED'; then
      echo "import FAILED en ${n}" >&2
      printf '%s\n' "$logs" | grep 'FAILED' >&2 || true
      exit 1
    fi
    if ! printf '%s\n' "$logs" | grep -q 'chr-launch: RouterOS ready'; then
      echo "esperando RouterOS ready: ${n}"
      pendiente=1
    fi
  done
  if [ "$pendiente" -eq 0 ]; then
    echo "los ocho CHR están listos"
    break
  fi
  if [ $(( $(date +%s) - inicio )) -gt "$limite" ]; then
    echo "tiempo agotado esperando RouterOS ready" >&2
    exit 1
  fi
  sleep 15
done

docker compose -f observabilidad/compose.yml up -d
docker compose -f observabilidad/compose.yml ps

# El compose ya existe en nms/. Se une a la red externa mpls-nos-mgmt,
# publica solo 127.0.0.1:8050 y no monta docker.sock. --build crea la
# imagen si falta o si el Dockerfile cambió. No se hace prune.
if [ -f nms/compose.yml ]; then
  echo "docker compose -f nms/compose.yml up -d --build"
  docker compose -f nms/compose.yml up -d --build
  docker compose -f nms/compose.yml ps
else
  echo "nms/compose.yml no está; el laboratorio queda sin el NMS." >&2
  exit 1
fi

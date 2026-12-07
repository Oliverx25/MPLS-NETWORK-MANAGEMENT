#!/usr/bin/env bash
# Regenera el mapa «Núcleo y sedes» después de mover un nodo en TopoViewer.
#
#   ./exportar-topologia.sh            exporta el bundle y reconstruye los tableros
#   ./exportar-topologia.sh --solo-tablero   reconstruye sin volver a exportar
#
# 1. Exporta mpls-nos.clab.yml + .annotations.json con el mismo Grafana bundle
#    que el TopoViewer, en un contenedor de Playwright (el host no necesita Node).
# 2. construir_dashboard.py toma ese bundle y escribe los JSON que Grafana
#    provisiona; Grafana los relee en menos de 30 s.
#
# CLAB_APP_REF fija la versión de containerlab-app. Por defecto, la etiqueta de
# la extensión instalada (0.28.0). La copia vive en ~/.cache/mpls-nos-export.
set -euo pipefail

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB="$(cd "$AQUI/../../.." && pwd)"
CACHE="${CACHE:-$HOME/.cache/mpls-nos-export}"
CLAB_APP_REF="${CLAB_APP_REF:-vscode-v0.28.0}"
IMAGEN="${IMAGEN:-mcr.microsoft.com/playwright:v1.63.0-noble}"

if [[ "${1:-}" != "--solo-tablero" ]]; then
  mkdir -p "$CACHE/home"
  if [[ ! -d "$CACHE/containerlab-app" ]]; then
    git clone -q --depth 1 --branch "$CLAB_APP_REF" \
      https://github.com/srl-labs/containerlab-app "$CACHE/containerlab-app"
  fi
  docker run --rm \
    -u "$(id -u):$(id -g)" \
    -e HOME=/cache/home \
    -e COREPACK_ENABLE_DOWNLOAD_PROMPT=0 \
    -e CLAB_APP=/cache/containerlab-app \
    -e TOPO=/lab/mpls-nos.clab.yml \
    -v "$CACHE:/cache" \
    -v "$LAB:/lab" \
    -w /cache/containerlab-app \
    "$IMAGEN" bash -c '
      set -e
      corepack pnpm install --frozen-lockfile --filter @containerlab/clab-ui... --filter containerlab-app >/dev/null
      corepack pnpm --dir packages/clab-ui run dev:ui-harness >/tmp/arnes.log 2>&1 &
      for _ in $(seq 1 120); do
        curl -fs http://127.0.0.1:5184/ >/dev/null 2>&1 && break
        sleep 1
      done
      node /lab/observabilidad/grafana/topologia/exportar-bundle.mjs
    '
fi

python3 "$LAB/observabilidad/grafana/construir_dashboard.py"

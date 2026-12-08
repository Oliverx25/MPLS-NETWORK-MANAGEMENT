#!/bin/bash
# Baja el NMS y la observabilidad de mpls-nos, y destruye solo ese laboratorio.
# No toca clab-mpls-empresa-* ni la red 172.20.21.0/24.
# No ejecuta docker system prune, volume prune ni network prune.
# El down del NMS no borra la red externa mpls-nos-mgmt ni hace prune de imágenes.
set -euo pipefail

cd "$(dirname "$0")/.."
RAIZ="$(pwd)"
TOPO_LOCAL="${RAIZ}/mpls-nos.clab.yml"

empresa_vivos() {
  docker ps --filter name=clab-mpls-empresa- --format '{{.Names}}' | wc -l
}

antes="$(empresa_vivos)"
echo "mpls-empresa en marcha antes: ${antes}"

# El nombre del proyecto está dentro de compose.yml, así que este down
# alcanza el stack aunque se hubiera levantado desde el otro árbol.
docker compose -f observabilidad/compose.yml down

# Proyecto mpls-nos-nms. La red de gestión es external: este down no la borra
# y no usa --volumes ni prune. Si el compose no está, no hay nada que bajar.
if [ -f nms/compose.yml ]; then
  docker compose -f nms/compose.yml down
fi

# Contenedor efímero de consultas SNMP, si una prueba lo dejó creado.
docker rm -f mpls-nos-snmp-tmp >/dev/null 2>&1 || true

topo_vivo=""
if docker inspect clab-mpls-nos-pe1 >/dev/null 2>&1; then
  topo_vivo="$(docker inspect clab-mpls-nos-pe1 --format '{{index .Config.Labels "clab-topo-file"}}')"
fi

destruir_topo() {
  local archivo="$1"
  case "$archivo" in
    *mpls-empresa*)
      echo "rechazado: ${archivo} no es mpls-nos" >&2
      exit 1
      ;;
  esac
  if [ ! -f "$archivo" ]; then
    echo "no está el archivo ${archivo}; no se destruye por esa vía"
    return 0
  fi
  if ! grep -q '^name: mpls-nos$' "$archivo"; then
    echo "rechazado: ${archivo} no declara name: mpls-nos" >&2
    exit 1
  fi
  echo "containerlab destroy -t ${archivo} --cleanup"
  containerlab destroy -t "$archivo" --cleanup
}

if [ -n "$topo_vivo" ]; then
  destruir_topo "$topo_vivo"
fi

# Si el laboratorio vivo apuntaba a otro árbol, este directorio generado
# puede seguir aquí. Solo se limpia la topología local mpls-nos.
if [ -f clab-mpls-nos/.state.clab.yaml ] && grep -q 'mpls-empresa' clab-mpls-nos/.state.clab.yaml; then
  echo "el estado local menciona mpls-empresa; no se limpia" >&2
  exit 1
fi
if [ "$topo_vivo" != "$TOPO_LOCAL" ]; then
  destruir_topo "$TOPO_LOCAL" || true
fi

despues="$(empresa_vivos)"
echo "mpls-empresa en marcha después: ${despues}"
if [ "$antes" != "$despues" ]; then
  echo "ERROR: cambió el número de contenedores mpls-empresa" >&2
  exit 1
fi

restantes="$(docker ps -a --filter name=clab-mpls-nos- --format '{{.Names}}' || true)"
if [ -n "$restantes" ]; then
  echo "siguen contenedores mpls-nos:" >&2
  echo "$restantes" >&2
  exit 1
fi
echo "mpls-nos destruido. mpls-empresa sigue igual."

# snmpget y snmpwalk reales.
# Si el anfitrión no tiene el cliente, se usa un contenedor efímero con
# --network host para que el origen siga siendo 172.20.22.1. No es un agente.

SNMP_CONTENEDOR="${SNMP_CONTENEDOR:-mpls-nos-snmp-tmp}"

snmp_preparar() {
  if command -v snmpget >/dev/null 2>&1 && command -v snmpwalk >/dev/null 2>&1; then
    SNMP_MODO=host
    return 0
  fi
  SNMP_MODO=contenedor
  if ! docker inspect "$SNMP_CONTENEDOR" >/dev/null 2>&1; then
    docker run -d --name "$SNMP_CONTENEDOR" --network host python:3.12-alpine sleep 7200 >/dev/null
  fi
  if ! docker exec "$SNMP_CONTENEDOR" sh -c 'command -v snmpget' >/dev/null 2>&1; then
    docker exec "$SNMP_CONTENEDOR" apk add --no-cache net-snmp-tools
  fi
}

snmp_exec() {
  if [ "${SNMP_MODO:-host}" = "host" ]; then
    "$@"
  else
    docker exec "$SNMP_CONTENEDOR" "$@"
  fi
}

snmp_limpiar() {
  if [ "${SNMP_MODO:-}" = "contenedor" ]; then
    docker rm -f "$SNMP_CONTENEDOR" >/dev/null 2>&1 || true
  fi
}

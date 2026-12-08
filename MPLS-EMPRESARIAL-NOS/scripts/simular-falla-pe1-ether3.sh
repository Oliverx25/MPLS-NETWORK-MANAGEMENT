#!/bin/bash
# Deshabilita pe1 ether3 por la API REST y la vuelve a dejar activa.
# La restauración va en un trap: corre aunque el sondeo SNMP falle.
# No toca ether1 ni ningún contenedor de mpls-empresa.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=lib/ros.sh
source scripts/lib/ros.sh
# shellcheck source=lib/snmp.sh
source scripts/lib/snmp.sh

# Segundos extra con ether3 apagada. El NMS abre el incidente tras
# NMS_MUESTRAS_INCIDENTE muestras consecutivas (por defecto 3) separadas
# por NMS_INTERVALO (por defecto 5 s). 0 deja la comprobación SNMP
# inmediata de la prueba de infraestructura. El trap restaura igual.
ESPERA_CAIDA="${ESPERA_CAIDA:-0}"
if ! [[ "$ESPERA_CAIDA" =~ ^[0-9]+$ ]]; then
  echo "ESPERA_CAIDA debe ser un entero de segundos" >&2
  exit 1
fi

PE="172.20.22.11"
COMUNIDAD="mpls-ro"
IF_NAME="1.3.6.1.2.1.31.1.1.1.1"
IF_ADMIN="1.3.6.1.2.1.2.2.1.7"
IF_OPER="1.3.6.1.2.1.2.2.1.8"

restaurado=0
restaurar() {
  if [ "$restaurado" -eq 1 ]; then
    return 0
  fi
  echo "restaurando pe1 ether3"
  ros POST "$PE" /rest/interface/set '{"numbers":"ether3","disabled":"false"}' >/dev/null
  restaurado=1
}
trap restaurar EXIT

snmp_preparar
trap 'restaurar; snmp_limpiar' EXIT

echo "deshabilitando pe1 ether3"
ros POST "$PE" /rest/interface/set '{"numbers":"ether3","disabled":"true"}' >/dev/null

# ifName: el índice no se supone. ether3 puede no ser el ifIndex 3.
walk="$(snmp_exec snmpwalk -m '' -v2c -c "$COMUNIDAD" -On -t 2 -r 1 "$PE" "$IF_NAME")"
indice="$(printf '%s\n' "$walk" | awk '
  {
    oid = $1
    valor = $0
    gsub(/"/, "", valor)
    if (valor ~ /ether3$/) {
      n = split(oid, partes, ".")
      print partes[n]
    }
  }
')"

if [ -z "$indice" ]; then
  echo "no se encontró ifName ether3" >&2
  echo "$walk" >&2
  exit 1
fi
echo "ifIndex de ether3: ${indice}"

admin="$(snmp_exec snmpget -m '' -v2c -c "$COMUNIDAD" -On -t 2 -r 1 "$PE" "${IF_ADMIN}.${indice}")"
oper="$(snmp_exec snmpget -m '' -v2c -c "$COMUNIDAD" -On -t 2 -r 1 "$PE" "${IF_OPER}.${indice}")"
echo "admin: ${admin}"
echo "oper: ${oper}"

# 2 es down en IF-MIB. Con MIBs vacías Net-SNMP imprime INTEGER: 2.
# El trap restaura aunque esta comprobación falle.
printf '%s\n' "$admin" | grep -Eq 'INTEGER: (down\()?2\)?'
printf '%s\n' "$oper" | grep -Eq 'INTEGER: (down\()?2\)?'

if [ "$ESPERA_CAIDA" -gt 0 ]; then
  echo "ether3 permanece apagada ${ESPERA_CAIDA} s para el umbral del NMS"
  sleep "$ESPERA_CAIDA"
fi

restaurar
echo "ether3 restaurada; comprobando ping de la empresa A"
docker exec clab-mpls-nos-pc-a ping -c 3 -W 3 10.20.20.10
snmp_limpiar
trap - EXIT
echo "falla simulada y restaurada"

#!/bin/sh
# Arranque de inet. Dos interfaces de documentación, sin reenvío entre ellas.
# eth1: 203.0.113.10/24 hacia ce1. eth2: 198.51.100.10/24 hacia ce-b1.
# eth0 queda para la gestión de Containerlab y no se usa como tránsito.
set -u

esperar() {
  n=0
  while ! ip link show dev "$1" >/dev/null 2>&1; do
    n=$((n + 1))
    if [ $((n % 15)) -eq 1 ]; then
      echo "arranque-inet: esperando $1" >&2
    fi
    sleep 1
  done
  ip link set dev "$1" up
}

sysctl -w net.ipv4.ip_forward=0 >/dev/null
esperar eth1
esperar eth2
sysctl -w net.ipv4.conf.all.forwarding=0 >/dev/null
sysctl -w net.ipv4.conf.eth1.forwarding=0 >/dev/null
sysctl -w net.ipv4.conf.eth2.forwarding=0 >/dev/null
ip addr replace 203.0.113.10/24 dev eth1
ip addr replace 198.51.100.10/24 dev eth2
# Conectadas, sí. Una ruta que cruce de una LAN a la otra, no.
ip route del 198.51.100.0/24 dev eth1 2>/dev/null || true
ip route del 203.0.113.0/24 dev eth2 2>/dev/null || true
echo "arranque-inet: forwarding=$(cat /proc/sys/net/ipv4/ip_forward)" >&2
exec python3 /opt/inet/servidor.py

#!/bin/sh
# Arranque de pc-a, pc-b, srv-a y srv-b.
# Espera eth1, pide la dirección con udhcpc y no deja que esa concesión
# sustituya la ruta default de eth0 (Docker, 172.20.22.1).
# Los servidores arrancan la API de pedidos. srv-b conserva el /32 en loopback.
set -u

esperar_eth1() {
  n=0
  while ! ip link show dev eth1 >/dev/null 2>&1; do
    n=$((n + 1))
    if [ $((n % 15)) -eq 1 ]; then
      echo "arranque-cliente: $(hostname) esperando eth1" >&2
    fi
    sleep 1
  done
  ip link set dev eth1 up
}

escribir_hook() {
  cat > /tmp/udhcpc-lan.sh << 'EOF'
#!/bin/sh
# Hook de udhcpc. Pone la dirección de la LAN y no instala ruta default.
set -u
caso="${1:-}"
interfaz="${interface:-eth1}"
if [ "$caso" = "deconfig" ]; then
  ip addr flush dev "$interfaz" 2>/dev/null || true
  exit 0
fi
if [ "$caso" != "bound" ] && [ "$caso" != "renew" ]; then
  exit 0
fi
mascara="${subnet:-}"
if [ "$mascara" != "255.255.255.0" ]; then
  echo "udhcpc: mascara inesperada '${mascara}'" >&2
  exit 1
fi
ip addr flush dev "$interfaz"
ip link set dev "$interfaz" up
ip addr add "${ip}/24" dev "$interfaz"
ip route del default dev "$interfaz" 2>/dev/null || true
umask 077
printf 'ip=%s\nsubnet=%s\nrouter=%s\ndns=%s\nlease=%s\nserverid=%s\n' \
  "${ip:-}" "${subnet:-}" "${router:-}" "${dns:-}" "${lease:-}" "${serverid:-}" \
  > /tmp/dhcp-opciones
EOF
  chmod +x /tmp/udhcpc-lan.sh
}

udhcpc_vivo() {
  [ -f /tmp/udhcpc.pid ] || return 1
  kill -0 "$(cat /tmp/udhcpc.pid)" 2>/dev/null
}

arrancar_udhcpc() {
  if udhcpc_vivo; then
    return 0
  fi
  # -f sigue en primer plano del job para poder renovar (SIGUSR1).
  # -r pide la reserva; el servidor la ata a la MAC del enlace.
  udhcpc -i eth1 -s /tmp/udhcpc-lan.sh -f -r "$1" -t 30 -T 3 -p /tmp/udhcpc.pid \
    >/tmp/udhcpc.log 2>&1 &
}

tiene_direccion() {
  ip -4 addr show dev eth1 | grep -q "inet ${1}/"
}

limpiar_default_lan() {
  ip route del default dev eth1 2>/dev/null || true
  ip route del default via 10.10.10.1 dev eth1 2>/dev/null || true
  ip route del default via 10.20.20.1 dev eth1 2>/dev/null || true
  ip route replace default via 172.20.22.1 dev eth0
}

aplicar_rutas() {
  case "$(hostname)" in
    pc-a)
      ip route replace 10.20.20.0/24 via 10.10.10.1 dev eth1 src 10.10.10.10
      ip route replace 10.202.20.10/32 via 10.10.10.1 dev eth1 src 10.10.10.10
      ip route replace 203.0.113.0/24 via 10.10.10.1 dev eth1 src 10.10.10.10
      ;;
    pc-b)
      ip route replace 10.20.20.0/24 via 10.10.10.1 dev eth1 src 10.10.10.10
      ip route replace 10.202.20.10/32 via 10.10.10.1 dev eth1 src 10.10.10.10
      ip route replace 198.51.100.0/24 via 10.10.10.1 dev eth1 src 10.10.10.10
      ;;
    srv-a)
      ip route replace 10.10.10.0/24 via 10.20.20.1 dev eth1 src 10.20.20.10
      ;;
    srv-b)
      ip addr replace 10.202.20.10/32 dev lo
      ip route replace 10.10.10.0/24 via 10.20.20.1 dev eth1 src 10.20.20.10
      ;;
    *)
      echo "arranque-cliente: hostname no reconocido: $(hostname)" >&2
      return 1
      ;;
  esac
  limpiar_default_lan
}

arrancar_api() {
  case "$(hostname)" in
    srv-a|srv-b) ;;
    *) return 0 ;;
  esac
  if [ -f /tmp/pedidos.pid ] && kill -0 "$(cat /tmp/pedidos.pid)" 2>/dev/null; then
    return 0
  fi
  python3 /opt/pedidos/server.py >/tmp/pedidos.log 2>&1 &
  echo $! > /tmp/pedidos.pid
}

echo "arranque-cliente: $(hostname) inicia" >&2
case "$(hostname)" in
  pc-a|pc-b) reserva=10.10.10.10 ;;
  srv-a|srv-b) reserva=10.20.20.10 ;;
  *)
    echo "arranque-cliente: este script solo vale para pc-a, pc-b, srv-a y srv-b" >&2
    exit 1
    ;;
esac

esperar_eth1
escribir_hook

while true; do
  arrancar_udhcpc "$reserva"
  if tiene_direccion "$reserva"; then
    break
  fi
  echo "arranque-cliente: $(hostname) esperando ${reserva}" >&2
  sleep 2
done

echo "arranque-cliente: $(hostname) tiene ${reserva}" >&2
while true; do
  arrancar_udhcpc "$reserva" || true
  if tiene_direccion "$reserva"; then
    aplicar_rutas || echo "arranque-cliente: $(hostname) no pudo reponer rutas" >&2
    arrancar_api || true
  fi
  sleep 2
done

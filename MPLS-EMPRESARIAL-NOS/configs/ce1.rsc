# CE1, sucursal de la empresa A, AS 65101.
# ether2 es el acceso al PE. ether3 es la LAN donde pc-a pide DHCP.
# La estática hacia 10.202.20.10/32 no se anuncia: el filtro de salida
# solo acepta 10.10.10.0/24, así que B no se alcanza desde aquí.
/ip address add address=192.168.1.1/31 interface=ether2 network=192.168.1.0
/ip address add address=10.10.10.1/24 interface=ether3 network=10.10.10.0
/ip route add dst-address=10.202.20.10/32 gateway=192.168.1.0 comment=no-anunciada
/ip settings set rp-filter=loose
# eBGP con PE1. Hacia el PE solo sale la LAN local. Desde el PE solo entra
# la LAN del otro sitio de la misma empresa.
/routing filter rule add chain=hacia-pe rule="if (dst==10.10.10.0/24) {accept} else {reject}"
/routing filter rule add chain=desde-pe rule="if (dst==10.20.20.0/24) {accept} else {reject}"
/routing bgp instance add name=base as=65101 router-id=10.10.10.1
/routing bgp connection add name=pe1 instance=base remote.address=192.168.1.0 remote.as=65000 local.address=192.168.1.1 local.role=ebgp afi=ip input.filter=desde-pe output.filter-chain=hacia-pe output.redistribute=connected,static

# SNMPv2c de solo lectura para el laboratorio.
# SNMPv3 con authPriv es la opción de producción: autenticación y cifrado
# por usuario, sin comunidad en claro. Este laboratorio no lo configura.
# RouterOS 7.24.5 no lista snmp en /ip service. El agente queda en la VRF
# mgmt, la comunidad solo acepta 172.20.22.0/24 y no tiene escritura.
# La regla de input cierra el UDP 161 que pudiera llegar por otra VRF.
/snmp set enabled=yes vrf=mgmt
/snmp community add name=mpls-ro addresses=172.20.22.0/24 security=none read-access=yes write-access=no
/snmp community disable [find where name=public]
/ip firewall filter add chain=input action=drop protocol=udp dst-port=161 src-address=!172.20.22.0/24 comment=snmp-solo-gestion

# DHCP de la sucursal A, solo en ether3. El pool no incluye la reserva.
/ip pool add name=lan-clientes ranges=10.10.10.100-10.10.10.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.10.10.0/24 gateway=10.10.10.1 dns-server=10.10.10.1
/ip dhcp-server lease add address=10.10.10.10 mac-address=02:10:10:00:00:0a server=lan comment=pc-a

# Documentación 203.0.113.0/24 hacia inet. Sin ruta por defecto.
# El filtro hacia-pe sigue rechazando todo lo que no es 10.10.10.0/24.
/ip address add address=203.0.113.1/24 interface=ether4 network=203.0.113.0
/ip firewall nat add chain=srcnat action=masquerade out-interface=ether4 src-address=10.10.10.0/24 comment=sucursal-a-inet

# P2, segundo router de tránsito. Tampoco ve las LAN de los clientes.
# ether2 viene de P1 y ether3 sigue hacia PE2: los dos van en el camino
# principal, con BFD. ether4 es el atajo directo desde PE1, costo 60.
/ip address add address=10.255.255.4/32 interface=lo network=10.255.255.4
/ip address add address=10.0.24.1/31 interface=ether2 network=10.0.24.0
/ip address add address=10.0.43.0/31 interface=ether3 network=10.0.43.0
/ip address add address=10.0.14.1/31 interface=ether4 network=10.0.14.0
/ip settings set rp-filter=loose
# Misma área 0 que el resto del núcleo. El costo 60 de ether4 deja ese
# atajo por debajo del camino PE1–P1–P2–PE2.
/routing ospf instance add name=core version=2 router-id=10.255.255.4
/routing ospf area add name=backbone area-id=0.0.0.0 instance=core
/routing ospf interface-template add interfaces=lo area=backbone cost=1 type=ptp
/routing bfd configuration add interfaces=ether2,ether3 comment=principal
/routing ospf interface-template add interfaces=ether2 area=backbone cost=10 type=ptp use-bfd=yes
/routing ospf interface-template add interfaces=ether3 area=backbone cost=10 type=ptp use-bfd=yes
/routing ospf interface-template add interfaces=ether4 area=backbone cost=60 type=ptp
# LDP intercambia etiquetas con PE1, P1 y PE2. El PHP hacia PE2 lo hace
# este router cuando anuncia implicit-null.
/mpls ldp add afi=ip lsr-id=10.255.255.4 disabled=no
/mpls ldp interface add interface=ether2
/mpls ldp interface add interface=ether3
/mpls ldp interface add interface=ether4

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

# P1, router de tránsito. No tiene BGP ni las LAN de las empresas:
# solo conmuta la etiqueta de transporte.
# ether2 va a PE1 (camino principal, costo 10, BFD). ether4 va a P2
# (costo 10, BFD). ether3 va a PE2 (costo 90, respaldo, sin BFD).
/ip address add address=10.255.255.2/32 interface=lo network=10.255.255.2
/ip address add address=10.0.12.1/31 interface=ether2 network=10.0.12.0
/ip address add address=10.0.23.0/31 interface=ether3 network=10.0.23.0
/ip address add address=10.0.24.0/31 interface=ether4 network=10.0.24.0
/ip settings set rp-filter=loose
# OSPF anuncia la loopback. El costo de cada enlace decide el camino PE1→PE2.
/routing ospf instance add name=core version=2 router-id=10.255.255.2
/routing ospf area add name=backbone area-id=0.0.0.0 instance=core
/routing ospf interface-template add interfaces=lo area=backbone cost=1 type=ptp
/routing bfd configuration add interfaces=ether2,ether4 comment=principal
/routing ospf interface-template add interfaces=ether2 area=backbone cost=10 type=ptp use-bfd=yes
/routing ospf interface-template add interfaces=ether3 area=backbone cost=90 type=ptp
/routing ospf interface-template add interfaces=ether4 area=backbone cost=10 type=ptp use-bfd=yes
# LDP en las tres interfaces de datos. Si cae ether2 o ether4, OSPF mueve
# el tráfico al enlace que siga arriba; LDP no decide el camino.
/mpls ldp add afi=ip lsr-id=10.255.255.2 disabled=no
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

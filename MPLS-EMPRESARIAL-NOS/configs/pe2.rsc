# PE2, borde del ISP del lado de los centros de datos, AS 65000.
# ether1 es la gestión. ether3 habla con el CE de A y ether5 con el de B.
# ether4 es el camino principal desde P2 (costo 10, con BFD). ether2 es el
# enlace largo hacia P1 (costo 90), respaldo si cae el camino principal.
/ip address add address=10.255.255.3/32 interface=lo network=10.255.255.3
/ip address add address=10.0.23.1/31 interface=ether2 network=10.0.23.0
/ip address add address=192.168.2.0/31 interface=ether3 network=192.168.2.0
/ip address add address=10.0.43.1/31 interface=ether4 network=10.0.43.0
/ip address add address=192.168.12.0/31 interface=ether5 network=192.168.12.0
/ip settings set rp-filter=loose
# Las mismas VRF que en PE1. El RD de CUST_B aquí es 65000:202, no el 65000:201 de PE1.
/ip vrf add name=CUST interfaces=ether3
/ip vrf add name=CUST_B interfaces=ether5
# OSPF del núcleo. BFD solo en ether4, que es el tramo principal P2–PE2.
/routing ospf instance add name=core version=2 router-id=10.255.255.3
/routing ospf area add name=backbone area-id=0.0.0.0 instance=core
/routing ospf interface-template add interfaces=lo area=backbone cost=1 type=ptp
/routing bfd configuration add interfaces=ether4 comment=principal
/routing ospf interface-template add interfaces=ether2 area=backbone cost=90 type=ptp
/routing ospf interface-template add interfaces=ether4 area=backbone cost=10 type=ptp use-bfd=yes
# LDP en los dos enlaces del núcleo. Las LAN de los clientes no se etiquetan aquí.
/mpls ldp add afi=ip lsr-id=10.255.255.3 disabled=no
/mpls ldp interface add interface=ether2
/mpls ldp interface add interface=ether4
# En este PE la LAN local de A es 10.20.20.0/24 y la remota es 10.10.10.0/24.
# B acepta además 10.202.20.10/32, que solo existe en su centro de datos.
/routing filter rule add chain=cust-in rule="if (dst==10.20.20.0/24) {accept} else {reject}"
/routing filter rule add chain=cust-out rule="if (dst==10.10.10.0/24) {accept} else {reject}"
/routing filter rule add chain=custb-in rule="if (dst==10.20.20.0/24) {accept}"
/routing filter rule add chain=custb-in rule="if (dst==10.202.20.10/32) {accept}"
/routing filter rule add chain=custb-in rule="reject"
/routing filter rule add chain=custb-out rule="if (dst==10.10.10.0/24) {accept} else {reject}"
# Sesión VPNv4 contra la loopback de PE1. El RT de cada empresa es el mismo
# en los dos PE; el RD de CUST_B cambia de un PE al otro.
/routing bgp instance add name=base as=65000 router-id=10.255.255.3
/routing bgp vpn add name=cust instance=base vrf=CUST route-distinguisher=65000:1 import.route-targets=65000:100 export.route-targets=65000:100 export.redistribute=bgp,connected label-allocation-policy=per-vrf
/routing bgp vpn add name=custb instance=base vrf=CUST_B route-distinguisher=65000:202 import.route-targets=65000:200 export.route-targets=65000:200 export.redistribute=bgp,connected,static label-allocation-policy=per-vrf
/routing bgp connection add name=vpn-pe1 instance=base remote.address=10.255.255.1 remote.as=65000 local.address=10.255.255.3 local.role=ibgp afi=vpnv4 multihop=yes nexthop-choice=force-self
/routing bgp connection add name=ce2 instance=base remote.address=192.168.2.1 remote.as=65102 local.address=192.168.2.0 local.role=ebgp vrf=CUST routing-table=CUST afi=ip input.filter=cust-in output.filter-chain=cust-out output.redistribute=bgp,bgp-mpls-vpn,connected,static
/routing bgp connection add name=ce-b2 instance=base remote.address=192.168.12.1 remote.as=65202 local.address=192.168.12.0 local.role=ebgp vrf=CUST_B routing-table=CUST_B afi=ip input.filter=custb-in output.filter-chain=custb-out output.redistribute=bgp,bgp-mpls-vpn,connected,static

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

# PE2 del piloto. Núcleo por ether2, acceso de CUST por ether3.
/ip address add address=10.255.255.3/32 interface=lo network=10.255.255.3
/ip address add address=10.0.23.1/31 interface=ether2 network=10.0.23.0
/ip address add address=192.168.2.0/31 interface=ether3 network=192.168.2.0
/ip settings set rp-filter=loose
/ip vrf add name=CUST interfaces=ether3
/routing ospf instance add name=core version=2 router-id=10.255.255.3
/routing ospf area add name=backbone area-id=0.0.0.0 instance=core
/routing ospf interface-template add interfaces=lo area=backbone cost=1 type=ptp
/routing bfd configuration add interfaces=ether2 comment=principal
/routing ospf interface-template add interfaces=ether2 area=backbone cost=10 type=ptp use-bfd=yes
/mpls ldp add afi=ip lsr-id=10.255.255.3 disabled=no
/mpls ldp interface add interface=ether2
/routing filter rule add chain=cust-in rule="if (dst==10.20.20.0/24) {accept} else {reject}"
/routing filter rule add chain=cust-out rule="if (dst==10.10.10.0/24) {accept} else {reject}"
/routing bgp instance add name=base as=65000 router-id=10.255.255.3
/routing bgp vpn add name=cust instance=base vrf=CUST route-distinguisher=65000:1 import.route-targets=65000:100 export.route-targets=65000:100 export.redistribute=bgp,connected label-allocation-policy=per-vrf
/routing bgp connection add name=vpn-pe1 instance=base remote.address=10.255.255.1 remote.as=65000 local.address=10.255.255.3 local.role=ibgp afi=vpnv4 multihop=yes nexthop-choice=force-self
/routing bgp connection add name=ce2 instance=base remote.address=192.168.2.1 remote.as=65102 local.address=192.168.2.0 local.role=ebgp vrf=CUST routing-table=CUST afi=ip input.filter=cust-in output.filter-chain=cust-out output.redistribute=bgp,bgp-mpls-vpn,connected,static

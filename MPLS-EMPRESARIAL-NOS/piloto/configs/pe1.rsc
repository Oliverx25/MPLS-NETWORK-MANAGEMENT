# PE1 del piloto. La loopback lo ya existe en CHR 7.24.5.
/ip address add address=10.255.255.1/32 interface=lo network=10.255.255.1
/ip address add address=192.168.1.0/31 interface=ether2 network=192.168.1.0
/ip address add address=10.0.12.0/31 interface=ether3 network=10.0.12.0
/ip settings set rp-filter=loose
/ip vrf add name=CUST interfaces=ether2
/routing ospf instance add name=core version=2 router-id=10.255.255.1
/routing ospf area add name=backbone area-id=0.0.0.0 instance=core
/routing ospf interface-template add interfaces=lo area=backbone cost=1 type=ptp
/routing bfd configuration add interfaces=ether3 comment=principal
/routing ospf interface-template add interfaces=ether3 area=backbone cost=10 type=ptp use-bfd=yes
/mpls ldp add afi=ip lsr-id=10.255.255.1 disabled=no
/mpls ldp interface add interface=ether3
/routing filter rule add chain=cust-in rule="if (dst==10.10.10.0/24) {accept} else {reject}"
/routing filter rule add chain=cust-out rule="if (dst==10.20.20.0/24) {accept} else {reject}"
/routing bgp instance add name=base as=65000 router-id=10.255.255.1
/routing bgp vpn add name=cust instance=base vrf=CUST route-distinguisher=65000:1 import.route-targets=65000:100 export.route-targets=65000:100 export.redistribute=bgp,connected label-allocation-policy=per-vrf
/routing bgp connection add name=vpn-pe2 instance=base remote.address=10.255.255.3 remote.as=65000 local.address=10.255.255.1 local.role=ibgp afi=vpnv4 multihop=yes nexthop-choice=force-self
/routing bgp connection add name=ce1 instance=base remote.address=192.168.1.1 remote.as=65101 local.address=192.168.1.0 local.role=ebgp vrf=CUST routing-table=CUST afi=ip input.filter=cust-in output.filter-chain=cust-out output.redistribute=bgp,bgp-mpls-vpn,connected,static

# P2. Penúltimo salto del camino principal hacia PE2.
/ip address add address=10.255.255.4/32 interface=lo network=10.255.255.4
/ip address add address=10.0.24.1/31 interface=ether2 network=10.0.24.0
/ip address add address=10.0.43.0/31 interface=ether3 network=10.0.43.0
/ip address add address=10.0.14.1/31 interface=ether4 network=10.0.14.0
/ip settings set rp-filter=loose
/routing ospf instance add name=core version=2 router-id=10.255.255.4
/routing ospf area add name=backbone area-id=0.0.0.0 instance=core
/routing ospf interface-template add interfaces=lo area=backbone cost=1 type=ptp
/routing bfd configuration add interfaces=ether2,ether3 comment=principal
/routing ospf interface-template add interfaces=ether2 area=backbone cost=10 type=ptp use-bfd=yes
/routing ospf interface-template add interfaces=ether3 area=backbone cost=10 type=ptp use-bfd=yes
/routing ospf interface-template add interfaces=ether4 area=backbone cost=60 type=ptp
/mpls ldp add afi=ip lsr-id=10.255.255.4 disabled=no
/mpls ldp interface add interface=ether2
/mpls ldp interface add interface=ether3
/mpls ldp interface add interface=ether4

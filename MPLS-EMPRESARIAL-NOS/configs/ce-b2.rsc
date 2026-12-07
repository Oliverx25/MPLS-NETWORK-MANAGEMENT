# CE del centro de datos B, AS 65202. Anuncia la LAN y el /32.
/ip address add address=192.168.12.1/31 interface=ether2 network=192.168.12.0
/ip address add address=10.20.20.1/24 interface=ether3 network=10.20.20.0
/ip route add dst-address=10.202.20.10/32 gateway=10.20.20.10
/ip settings set rp-filter=loose
/routing filter rule add chain=hacia-pe rule="if (dst==10.20.20.0/24) {accept}"
/routing filter rule add chain=hacia-pe rule="if (dst==10.202.20.10/32) {accept}"
/routing filter rule add chain=hacia-pe rule="reject"
/routing filter rule add chain=desde-pe rule="if (dst==10.10.10.0/24) {accept} else {reject}"
/routing bgp instance add name=base as=65202 router-id=10.20.20.1
/routing bgp connection add name=pe2 instance=base remote.address=192.168.12.0 remote.as=65000 local.address=192.168.12.1 local.role=ebgp afi=ip input.filter=desde-pe output.filter-chain=hacia-pe output.redistribute=connected,static

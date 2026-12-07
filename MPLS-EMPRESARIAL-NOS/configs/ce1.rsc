# CE1, empresa A, AS 65101. La estática del /32 de B no entra en el filtro de salida.
/ip address add address=192.168.1.1/31 interface=ether2 network=192.168.1.0
/ip address add address=10.10.10.1/24 interface=ether3 network=10.10.10.0
/ip route add dst-address=10.202.20.10/32 gateway=192.168.1.0 comment=no-anunciada
/ip settings set rp-filter=loose
/routing filter rule add chain=hacia-pe rule="if (dst==10.10.10.0/24) {accept} else {reject}"
/routing filter rule add chain=desde-pe rule="if (dst==10.20.20.0/24) {accept} else {reject}"
/routing bgp instance add name=base as=65101 router-id=10.10.10.1
/routing bgp connection add name=pe1 instance=base remote.address=192.168.1.0 remote.as=65000 local.address=192.168.1.1 local.role=ebgp afi=ip input.filter=desde-pe output.filter-chain=hacia-pe output.redistribute=connected,static

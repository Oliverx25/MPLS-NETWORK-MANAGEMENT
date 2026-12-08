# DHCP del centro de datos B, solo en ether3. El /32 de srv-b no sale de aquí.
/ip pool add name=lan-clientes ranges=10.20.20.100-10.20.20.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.20.20.0/24 gateway=10.20.20.1 dns-server=10.20.20.1
/ip dhcp-server lease add address=10.20.20.10 mac-address=02:20:20:00:00:0b server=lan comment=srv-b

# DHCP de la sucursal A, solo en ether3. El pool no incluye la reserva.
/ip pool add name=lan-clientes ranges=10.10.10.100-10.10.10.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.10.10.0/24 gateway=10.10.10.1 dns-server=10.10.10.1
/ip dhcp-server lease add address=10.10.10.10 mac-address=02:10:10:00:00:0a server=lan comment=pc-a

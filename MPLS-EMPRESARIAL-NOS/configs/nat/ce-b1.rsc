# Documentación 198.51.100.0/24 hacia inet. Sin ruta por defecto.
# El filtro hacia-pe sigue rechazando todo lo que no es 10.10.10.0/24.
/ip address add address=198.51.100.1/24 interface=ether4 network=198.51.100.0
/ip firewall nat add chain=srcnat action=masquerade out-interface=ether4 src-address=10.10.10.0/24 comment=sucursal-b-inet

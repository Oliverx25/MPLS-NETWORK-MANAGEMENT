# Documentación 203.0.113.0/24 hacia inet. Sin ruta por defecto.
# El filtro hacia-pe sigue rechazando todo lo que no es 10.10.10.0/24.
/ip address add address=203.0.113.1/24 interface=ether4 network=203.0.113.0
/ip firewall nat add chain=srcnat action=masquerade out-interface=ether4 src-address=10.10.10.0/24 comment=sucursal-a-inet

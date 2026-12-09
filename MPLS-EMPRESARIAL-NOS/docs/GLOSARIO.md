# Glosario breve

Las siglas de la L3VPN (MPLS, OSPF, LDP, BGP, VRF, RD, RT, PHP, BFD, CHR) y el recorrido de un pedido están explicados con detalle en [GLOSARIO_Y_EXPLICACION.md](../GLOSARIO_Y_EXPLICACION.md). Aquí quedan las que usa este cierre, con la definición corta que hace falta para leer el NMS, DHCP y NAT.

| Sigla | Significado en este laboratorio |
| --- | --- |
| NMS | Network Management System. El proceso Python de `nms/` que sondea SNMP, guarda incidentes y dibuja la topología en Dash. |
| SNMP | Simple Network Management Protocol. Aquí es la versión 2c, comunidad `mpls-ro`, solo lectura, origen `172.20.22.0/24`, agente de RouterOS 7.24.5. |
| MIB | Management Information Base. El conjunto de objetos que el agente expone. Se usan IF-MIB y SNMPv2-MIB, por OID numérico. |
| OID | Object Identifier. Por ejemplo `1.3.6.1.2.1.1.5.0` es `sysName` y `1.3.6.1.2.1.31.1.1.1.6` es `ifHCInOctets`. |
| ifIndex | Índice numérico de una interfaz dentro del agente. En PE1, `ether3` es el índice 4. No se deduce del número del nombre. |
| Counter64 | Contador de 64 bits. `ifHCInOctets` e `ifHCOutOctets` respondieron así en los ocho CHR. |
| DHCP | Dynamic Host Configuration Protocol. El servidor está en `ether3` de cada CE. Los clientes usan `udhcpc`. La concesión es de 600 s. |
| DORA | Discover, Offer, Request, ACK. El intercambio con el que un cliente obtiene la concesión. Capturado en `pc-a`. |
| T1 | Instante en el que el cliente intenta renovar, por defecto a la mitad de la concesión (300 s de 600). Esa espera espontánea no se capturó. |
| NAT | Network Address Translation. En `ce1` y `ce-b1`, `srcnat masquerade` si la salida es `ether4` y el origen es `10.10.10.0/24`. |
| VRF | Virtual Routing and Forwarding. `CUST` para la empresa A y `CUST_B` para la B. La gestión vive en `mgmt`. |
| CE | Customer Edge. `ce1`, `ce2`, `ce-b1`, `ce-b2`. |
| PE | Provider Edge. `pe1` y `pe2`. |
| P | Provider. `p` (P1) y `p2` (P2). No hablan BGP. |
| L3VPN | VPN de capa 3 sobre MPLS. El núcleo conmuta etiquetas; cada empresa conserva sus direcciones. |
| MPLS | Multiprotocol Label Switching. La etiqueta de transporte y, debajo, la etiqueta VPN. |
| CHR | Cloud Hosted Router, la imagen `mikrotik/chr:7.24.5`. |
| REST | La API HTTP de RouterOS en el puerto 80. El script de falla la usa para deshabilitar `ether3`. La detección del NMS es SNMP, no esta API. |
| SQLite | El archivo `nms/datos/nms.sqlite`, con incidentes y avisos. No se versiona. |
| Dash | El marco de la interfaz, versión 2.18.2, con Cytoscape 1.0.2 para el mapa. |
| Twilio | Proveedor alternativo de WhatsApp. Solo entra si `WHATSAPP_PROVIDER=twilio` y las credenciales están completas. |
| CallMeBot | Proveedor alternativo. Fue el canal principal hasta alcanzar el límite diario. No se usa de respaldo mientras el proveedor es `meta`. |
| WhatsApp | El canal de aviso. El proveedor principal es la Cloud API de Meta. Un HTTP 200 con `wamid` es aceptación de la solicitud, no entrega al teléfono. El modo prueba no envía. |
| Grafana | El tablero en `127.0.0.1:3001`. Su health respondió. Su mapa no incluye `inet`. |
| inet | Nodo de prueba con `203.0.113.10` y `198.51.100.10`, sin reenvío entre las dos interfaces. |
| Containerlab | El orquestador del laboratorio. El nombre es `mpls-nos`. El paralelo `mpls-empresa` no se toca. |

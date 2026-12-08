# Auditoría inicial de mpls-nos

Fecha de la toma: 2026-12-07, antes de cambiar configuraciones. La hora del anfitrión al cerrar esta lectura fue 23:26 UTC. No se modificó ningún router, no se paró ningún contenedor y no se tocó el laboratorio FRR `mpls-empresa` (`172.20.21.0/24`).

La línea base responde. No hizo falta corregir la VPN antes de seguir.

## Dónde está el laboratorio vivo

Los contenedores `clab-mpls-nos-*` llevan unas tres horas en marcha y fueron desplegados desde el otro árbol:

- Topología: `/home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS/mpls-nos.clab.yml`
- Directorio de nodo (ejemplo PE1): `/home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS/clab-mpls-nos/pe1`
- Imagen: `mikrotik/chr:7.24.5`
- Gestión del anfitrión: `172.20.22.1/24` en el puente `br-ce95b6716fe9`, red Docker `mpls-nos-mgmt`
- Containerlab: 0.83.0

El compose en ejecución es el proyecto `mpls-nos-observabilidad`, arrancado desde `/home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS/observabilidad` (colector, Prometheus y Grafana, este último con dos días de actividad). Grafana escucha solo en `127.0.0.1:3001`. El proyecto viejo `mpls-observabilidad` está parado (`Exited`); no se tocó.

En paralelo siguen arriba los doce contenedores `clab-mpls-empresa-*` (FRR y clientes). Su red es `mpls-empresa-mgmt`, `172.20.21.1/24`. No hay un Grafana de ese laboratorio escuchando en el puerto 3000.

Los clientes montan, en solo lectura, `../MPLS-EMPRESARIAL/apps/pedidos` y `../MPLS-EMPRESARIAL/scripts/arranque.sh` del árbol antiguo. En este repositorio ese camino relativo no existe: hay que copiar la aplicación y apuntar los binds aquí antes de redesplegar.

## Topología declarada

`mpls-nos.clab.yml` de este repositorio coincide con la que está en marcha: doce nodos, gestión `172.20.22.0/24`, ocho CHR y cuatro Alpine. No hay nodo `inet` ni DHCP. Las LAN de datos siguen siendo `10.10.10.0/24` (sucursales) y `10.20.20.0/24` (centros de datos). El `/32` `10.202.20.10` está en el loopback de `srv-b` y como estática en `ce-b2` (`gateway=10.20.20.10`) y en `ce1` (comentario `no-anunciada`, fuera del filtro `hacia-pe`).

Direcciones de gestión:

| Nodo | Gestión |
| --- | --- |
| pe1, p, pe2, p2 | 172.20.22.11–14 |
| ce1, ce2, ce-b1, ce-b2 | 172.20.22.21–24 |
| pc-a, pc-b, srv-a, srv-b | 172.20.22.31–34 |

VRF y VPN, tal como están en los `.rsc` y como respondió la API:

| VRF | RD en PE1 | RD en PE2 | RT | Interfaces |
| --- | --- | --- | --- | --- |
| CUST | 65000:1 | 65000:1 | 65000:100 | PE1 ether2, PE2 ether3 |
| CUST_B | 65000:201 | 65000:202 | 65000:200 | PE1 ether5, PE2 ether5 |

`ether1` de cada CHR queda en la VRF `mgmt`, fuera de OSPF, LDP y de las VRF de cliente. Los filtros `hacia-pe` de los CE aceptan solo la LAN propia (y el `/32` en `ce-b2`). No hay ruta por defecto en los `.rsc`.

## Comandos

La API REST se consultó en el puerto 80 con las credenciales que ya usa el colector (`ROS_USUARIO` / `ROS_CLAVE`). No se imprimen aquí. Los ping salieron con `docker exec` y dos paquetes, espera de 2 s.

Identidad y servicio SNMP: `GET /rest/system/identity` y `GET /rest/ip/service` en los ocho CHR, más `GET /rest/snmp` y `GET /rest/snmp/community` en PE1.

OSPF: `GET /rest/routing/ospf/neighbor` en pe1, p, pe2 y p2.

LDP: `GET /rest/mpls/ldp/neighbor` en los mismos cuatro.

BGP: `GET /rest/routing/bgp/session` en pe1, pe2 y los cuatro CE.

VRF y VPNv4: `GET /rest/ip/vrf`, `GET /rest/routing/bgp/vpn` y las rutas activas `GET /rest/routing/route` en PE1.

Conectividad:

```text
docker exec clab-mpls-nos-pc-a ping -c 2 -W 2 10.20.20.10
docker exec clab-mpls-nos-pc-a ping -c 2 -W 2 10.202.20.10
docker exec clab-mpls-nos-pc-b ping -c 2 -W 2 10.20.20.10
docker exec clab-mpls-nos-pc-b ping -c 2 -W 2 10.202.20.10
docker exec clab-mpls-nos-srv-a ping -c 2 -W 2 10.10.10.10
docker exec clab-mpls-nos-srv-b ping -c 2 -W 2 10.10.10.10
docker exec clab-mpls-nos-srv-b ping -c 2 -W 2 10.202.20.10
```

Grafana: `curl -fsS http://127.0.0.1:3001/api/health` y `GET /api/search?type=dash-db`.

SNMP desde el anfitrión: un GET SNMPv2c a UDP/161 de PE1 (comunidad de prueba `public`, porque el agente aún no está configurado) y un connect TCP/161.

## Resultados

### Identidad

Los ocho CHR respondieron HTTP 200. La identidad de cada uno es su nombre (`pe1`, `p`, `pe2`, `p2`, `ce1`, `ce2`, `ce-b1`, `ce-b2`). En el registro de PE1 aparece `chr-launch: RouterOS ready` y `chr-launch: startup config imported`.

### OSPF

Todas las adyacencias del núcleo estaban en `Full` (área `backbone`). La antigüedad de la adyacencia rondaba las 2 h 44 min.

| Router | Vecino (router-id) | Dirección | Interfaz | Estado |
| --- | --- | --- | --- | --- |
| pe1 | 10.255.255.2 | 10.0.12.1 | ether3 | Full |
| pe1 | 10.255.255.4 | 10.0.14.1 | ether4 | Full |
| p | 10.255.255.1 | 10.0.12.0 | ether2 | Full |
| p | 10.255.255.3 | 10.0.23.1 | ether3 | Full |
| p | 10.255.255.4 | 10.0.24.1 | ether4 | Full |
| pe2 | 10.255.255.2 | 10.0.23.0 | ether2 | Full |
| pe2 | 10.255.255.4 | 10.0.43.0 | ether4 | Full |
| p2 | 10.255.255.2 | 10.0.24.0 | ether2 | Full |
| p2 | 10.255.255.3 | 10.0.43.1 | ether3 | Full |
| p2 | 10.255.255.1 | 10.0.14.0 | ether4 | Full |

Eso cubre el camino principal PE1–P–P2–PE2 y los atajos PE1–P2 y P–PE2.

### LDP

Vecinos con `operational=true`:

| Router | Transportes |
| --- | --- |
| pe1 | 10.255.255.2, 10.255.255.4 |
| p | 10.255.255.1, 10.255.255.3, 10.255.255.4 |
| pe2 | 10.255.255.2, 10.255.255.4 |
| p2 | 10.255.255.1, 10.255.255.2, 10.255.255.3 |

### MP-BGP VPNv4 y eBGP

Sesiones `established=true`:

| Router | Sesión | Remoto | AFI | Prefijos |
| --- | --- | --- | --- | --- |
| pe1 | ce1-1 | 192.168.1.1 en CUST, AS 65101 | ip | 2 |
| pe1 | ce-b1-1 | 192.168.11.1 en CUST_B, AS 65201 | ip | 2 |
| pe1 | vpn-pe2-1 | 10.255.255.3, AS 65000 | vpnv4 | 10 |
| pe2 | ce2-1 | 192.168.2.1 en CUST, AS 65102 | ip | 2 |
| pe2 | ce-b2-1 | 192.168.12.1 en CUST_B, AS 65202 | ip | 4 |
| pe2 | vpn-pe1-1 | 10.255.255.1, AS 65000 | vpnv4 | 8 |
| ce1 | pe1-1 | 192.168.1.0, AS 65000 | ip | establecida |
| ce2 | pe2-1 | 192.168.2.0, AS 65000 | ip | establecida |
| ce-b1 | pe1-1 | 192.168.11.0, AS 65000 | ip | establecida |
| ce-b2 | pe2-1 | 192.168.12.0, AS 65000 | ip | establecida |

El tiempo de las sesiones de PE1 rondaba las 2 h 41 min.

### VRF y rutas activas en PE1

VRF presentes en PE1 y PE2: `CUST`, `CUST_B`, `mgmt` (ether1) y `main`.

VPN de PE1: `cust` RD `65000:1` RT `65000:100`; `custb` RD `65000:201` RT `65000:200`. En PE2, `custb` usa RD `65000:202` y el mismo RT `65000:200`.

Rutas activas relevantes en PE1 (70 rutas en total; se listan las de interés):

- `main` `10.255.255.3/32` por `10.0.12.1%ether3`, tabla OSPF `core` (camino principal).
- `CUST` `10.10.10.0/24` por `192.168.1.1` en ether2 (eBGP).
- `CUST` `10.20.20.0/24` importada por VPNv4 desde `10.255.255.3`, salto `10.0.12.1%ether3`.
- `CUST_B` `10.10.10.0/24` por `192.168.11.1` en ether5.
- `CUST_B` `10.20.20.0/24` y `10.202.20.10/32` importadas por VPNv4 desde `10.255.255.3`.

### Conectividad e aislamiento

Los clientes tenían dirección estática, no DHCP. `pc-a` y `pc-b`: `10.10.10.10/24` en eth1. `srv-a` y `srv-b`: `10.20.20.10/24` en eth1. `srv-b` además `10.202.20.10/32` en `lo`. La ruta por defecto de los cuatro es `172.20.22.1` por eth0.

| Prueba | Resultado |
| --- | --- |
| pc-a → 10.20.20.10 | 2/2, ttl 60, rtt 3.4–9.8 ms |
| pc-a → 10.202.20.10 | 2 enviados, 0 respuestas (100 % de pérdida) |
| pc-b → 10.20.20.10 | 2/2, ttl 60, rtt 4.3–8.6 ms |
| pc-b → 10.202.20.10 | 2/2, ttl 60, rtt 3.9–8.3 ms |
| srv-a → 10.10.10.10 | 2/2, ttl 60 |
| srv-b → 10.10.10.10 | 2/2, ttl 60 |
| srv-b → 10.202.20.10 | 2/2, ttl 64, rtt ~0.05 ms (es su propio loopback) |

`pc-a` tiene ruta hacia `10.202.20.10/32` por `10.10.10.1` y aun así no obtiene respuesta. El aislamiento es de la VPN, no de una ruta ausente en el cliente. `pc-b` sí llega a ese `/32`.

### Grafana

`GET /api/health` devolvió `database: ok`, versión `11.6.3`, commit `2187e5a58be60393219b4052f33dab22fffa8158`. La raíz respondió HTTP 200. Los tableros publicados son Detalle de protocolos (`l3vpn-detalle`), Detalle del enlace (`l3vpn-enlace`), Operación de la L3VPN empresarial (`l3vpn-operacion`) y Recursos de la VM (`l3vpn-recursos`).

### SNMP

En PE1, `/snmp` tiene `enabled=false` y `vrf=mgmt`. La comunidad `public` existe, con `addresses=::/0`, lectura sí y escritura no, pero el agente está apagado. En `/ip/service` de PE1 no hay una entrada llamada `snmp` (sí www, ssh, api, winbox y los puertos de BGP, LDP y BFD). Los otros siete CHR tampoco tienen un servicio `snmp` en esa lista.

Un GET SNMPv2c a UDP/161 de `172.20.22.11` terminó en `TimeoutError` a los 2 s. TCP/161 devolvió `ConnectionRefusedError` (errno 111). El agente no está habilitado. Esta comprobación usa la comunidad de fábrica `public` solo para demostrar que nadie responde; no queda configurada como comunidad del laboratorio.

### Herramientas del anfitrión

`tcpdump` y `nsenter` están instalados. `snmpget` y `snmpwalk` no. `sudo apt-get` pide contraseña (`sudo: a password is required`), así que no se instaló el paquete `snmp` en el anfitrión. Las pruebas posteriores de SNMP, si el cliente sigue ausente, tienen que usar un contenedor efímero con Net-SNMP y la red del anfitrión, para que el origen sea `172.20.22.1`. Ese contenedor no sustituye al agente de RouterOS.

## Conclusión

OSPF, LDP, las dos VRF, la sesión VPNv4 y el eBGP de las cuatro sedes están establecidos. La misma empresa se alcanza en los dos sentidos. `10.202.20.10` solo responde desde B. Grafana en `127.0.0.1:3001` está sana. No hay nada que reparar en la VPN antes de añadir SNMP, DHCP e `inet`.

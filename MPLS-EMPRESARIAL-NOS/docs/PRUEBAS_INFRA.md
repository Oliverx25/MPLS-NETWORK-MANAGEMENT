# Pruebas de infraestructura

Hechas el 2026-12-07, después de redesplegar `mpls-nos` desde este repositorio. El laboratorio FRR siguió con 12 contenedores `clab-mpls-empresa-*` antes y después. No se usó `docker system prune` ni se tocó su red.

`sudo apt-get install snmp` no se pudo ejecutar: `sudo: a password is required`. Las consultas SNMP salieron de un contenedor efímero `python:3.12-alpine` con el paquete Alpine `net-snmp-tools` 5.9.5.2 y `--network host`. La ruta hacia PE1 era `172.20.22.11 dev br-229144133dd4 src 172.20.22.1`. El contenedor `mpls-nos-snmp-tmp` se borró al terminar. No sustituye al agente de RouterOS.

`nsenter` en el anfitrión respondió `Permission denied` al entrar en el netns de un contenedor. Las capturas se hicieron con otro contenedor unido a la red del nodo (`--network container:…`) y `tcpdump` escribiendo en `docs/evidencias/`.

## Despliegue

1. `docker compose -f observabilidad/compose.yml down` bajó solo el proyecto `mpls-nos-observabilidad`.
2. `containerlab destroy -t` del archivo que poseía los contenedores, `/home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS/mpls-nos.clab.yml`, con `--cleanup`.
3. Segundo destroy del archivo de este árbol: no quedaban contenedores y se quitó el directorio generado local.
4. `containerlab deploy -t` de este `mpls-nos.clab.yml`. Los enlaces de `inet` quedaron `ce1:eth3 (ether4) ▪┄┄▪ inet:eth1` y `ce-b1:eth3 (ether4) ▪┄┄▪ inet:eth2`.
5. Los ocho CHR escribieron `chr-launch: startup config imported` y `chr-launch: RouterOS ready`. Ninguno mostró `startup config import FAILED`.
6. `docker compose -f observabilidad/compose.yml up -d` volvió a dejar Grafana en `127.0.0.1:3001`.

Al terminar el deploy ya existía `nms/compose.yml`, creado por el otro agente. El script lo detectó y no lo levantó ni lo reescribió.

La MAC del enlace se comprobó antes, en un laboratorio aparte `mac-schema-check` (red `172.31.250.0/24`, dos Alpine). Con `type: veth` y el extremo en forma de objeto, `eth1` de `a` salió con `02:10:10:00:00:0a`. Sin `type: veth`, Containerlab 0.83 rechaza el mapa (`cannot unmarshal !!map into string`). Ese laboratorio se destruyó con `--cleanup`. `mpls-empresa` y `mpls-nos` seguían en 12 contenedores cada uno.

## SNMP

`snmpget` de `1.3.6.1.2.1.1.5.0` en los ocho:

| Router | sysName |
| --- | --- |
| 172.20.22.11–14 | pe1, p, pe2, p2 |
| 172.20.22.21–24 | ce1, ce2, ce-b1, ce-b2 |

La comunidad `public` contra PE1 terminó en `Timeout: No Response from 172.20.22.11`.

`ifName` (`1.3.6.1.2.1.31.1.1.1.1`) en PE1:

| ifIndex | ifName |
| --- | --- |
| 1 | lo |
| 2 | ether1 |
| 3 | ether2 |
| 4 | ether3 |
| 5 | ether4 |
| 6 | ether5 |

`ether3` es el índice 4, no el 3. `ifHCInOctets` (`1.3.6.1.2.1.31.1.1.1.6`) responde `Counter64` en los ocho. No hizo falta caer a los contadores de 32 bits. La salida completa está en `docs/evidencias/snmp.txt`.

## Baja de pe1 ether3

`scripts/simular-falla-pe1-ether3.sh` deshabilitó `ether3` por `POST /rest/interface/set` y la restauración iba en un `trap`. Con la interfaz caída, SNMP devolvió:

```text
ifIndex de ether3: 4
admin: .1.3.6.1.2.1.2.2.1.7.4 = INTEGER: 2
oper:  .1.3.6.1.2.1.2.2.1.8.4 = INTEGER: 2
```

`2` es down en IF-MIB. Después de restaurar, el primer ping de `pc-a` a `10.20.20.10` perdió el primer paquete (2 respuestas de 3, 33 % de pérdida) mientras OSPF volvía. Un segundo ping, ya con la vecindad `ether3` en `Full` hacia `10.0.12.1` y la sesión `vpn-pe2-1` en `vpnv4` established, fue 3/3, ttl 60, rtt 3.5–6.2 ms. `ether3` quedó `disabled=false` y `running=true`. Registro en `docs/evidencias/falla-ether3.txt`.

## DHCP

Los cuatro clientes recibieron la reserva. Concesión 600 s. La ruta por defecto siguió siendo `172.20.22.1 dev eth0`.

| Nodo | MAC eth1 | IP | Máscara | Gateway | DNS |
| --- | --- | --- | --- | --- | --- |
| pc-a | 02:10:10:00:00:0a | 10.10.10.10/24 | 255.255.255.0 | 10.10.10.1 | 10.10.10.1 |
| pc-b | 02:10:10:00:00:0b | 10.10.10.10/24 | 255.255.255.0 | 10.10.10.1 | 10.10.10.1 |
| srv-a | 02:20:20:00:00:0a | 10.20.20.10/24 | 255.255.255.0 | 10.20.20.1 | 10.20.20.1 |
| srv-b | 02:20:20:00:00:0b | 10.20.20.10/24 | 255.255.255.0 | 10.20.20.1 | 10.20.20.1 |

`srv-b` conserva `10.202.20.10/32` en `lo`. `pc-a` tiene ruta a `203.0.113.0/24` y no a `198.51.100.0/24`. `pc-b` al revés. Los dos PC tienen `10.202.20.10/32` por su gateway.

La API respondió desde cada sucursal: `pc-a` obtuvo `{"empresa":"A","estado":"ok"}` (HTTP 200) y `pc-b` `{"empresa":"B","estado":"ok"}`.

Ping intraempresa, 2/2 y ttl 60: `pc-a` y `srv-a` hacia la otra sede de A; `pc-b` y `srv-b` hacia la otra sede de B. `pc-a` hacia `10.202.20.10`: 2 enviados, 0 respuestas. `pc-b` hacia ese `/32`: 2/2.

Captura DORA de `pc-a` (`docs/evidencias/dora-pc-a.pcap`, 1456 bytes), provocada al reiniciar `udhcpc`:

- Discover, con Requested-IP `10.10.10.10`
- Offer: máscara `255.255.255.0`, gateway `10.10.10.1`, DNS `10.10.10.1`, lease 600, servidor `10.10.10.1`, Your-IP `10.10.10.10`
- Request y ACK con las mismas opciones

La renovación (`docs/evidencias/renovacion-pc-a.pcap`, 740 bytes) se pidió con `SIGUSR1` a `udhcpc`, no esperando el T1 de 300 s. El paquete es Request con Client-IP `10.10.10.10` y el servidor contesta ACK con Your-IP `10.10.10.10`. No hay Discover. El registro del cliente dice `sending renew to server 10.10.10.1`. Después, la default sigue en eth0.

## NAT

`inet` tiene `ip_forward=0`, `203.0.113.10/24` en eth1 y `198.51.100.10/24` en eth2. No hay ruta que cruce los dos prefijos. PE1 no tiene ninguna ruta `203.0.113` ni `198.51.100`. En ce1 la única `0.0.0.0/0` está en la tabla `mgmt` (`172.20.22.1@mgmt`); la pone el arranque de Containerlab para la gestión. El `.rsc` no añade default en la tabla principal.

Regla de ce1, antes de cualquier HTTP: `srcnat masquerade`, `out-interface=ether4`, `src-address=10.10.10.0/24`, 0 paquetes y 0 bytes.

Secuencia medida en esa regla:

| Momento | Paquetes | Bytes |
| --- | --- | --- |
| Antes del primer HTTP | 0 | 0 |
| Después del primer `wget` a 203.0.113.10 | 1 | 60 |
| Después de 3 ping MPLS a 10.20.20.10 | 1 | 60 |
| Después de otro `wget` | 2 | 120 |
| Al cerrar, tras la captura | 3 | 180 |

El ping MPLS no movió el contador. La captura de ese ping en eth1 de `pc-a` muestra `10.10.10.10 > 10.20.20.10 ICMP echo request` y la respuesta, sin cambiar el origen. El archivo `mpls-sin-nat-inet.pcap` mide 24 bytes: es solo la cabecera pcap, `tcpdump -r` no imprime paquetes. Ese ICMP no salió por ether4.

El HTTP sí se traduce. Misma secuencia TCP `608110717`:

- En la LAN (`nat-lan-pc-a.pcap`): `10.10.10.10.46734 > 203.0.113.10.80` y la respuesta `HTTP/1.1 200 OK` de vuelta a `10.10.10.10`.
- En inet eth1 (`nat-inet-eth1.pcap`): `203.0.113.1.46734 > 203.0.113.10.80` y la respuesta hacia `203.0.113.1`.

El cuerpo que recibió `wget` fue `origen=203.0.113.1 destino=203.0.113.10`.

`pc-a` hacia `http://198.51.100.10/` agotó el tiempo (`wget: download timed out`).

Empresa B, misma prueba. `wget` desde `pc-b` imprimió `origen=198.51.100.1 destino=198.51.100.10`. La regla de ce-b1 contaba 1 paquete y 60 bytes tras el primer acceso; la captura posterior es otro flujo:

- LAN (`nat-lan-pc-b.pcap`): `10.10.10.10.36390 > 198.51.100.10.80`, secuencia `891815196`, respuesta HTTP 200 a `10.10.10.10`.
- inet eth2 (`nat-inet-eth2.pcap`): `198.51.100.1.36390 > 198.51.100.10.80`, la misma secuencia, respuesta hacia `198.51.100.1`.

## Grafana

Después del redespliegue y otra vez al final, `GET http://127.0.0.1:3001/api/health` devolvió `database: ok` y versión `11.6.3`.

## Lo que no se hizo

- No se esperó el T1 natural de 300 s. La renovación capturada es la de `SIGUSR1`.
- No hay SNMPv3, traps ni SET.
- El paquete `snmp` del anfitrión no se instaló, por la contraseña de sudo.
- `nms/` no se editó. El mapa de Grafana no se regeneró: no muestra el nodo `inet`.

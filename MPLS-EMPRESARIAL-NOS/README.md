# MPLS-EMPRESARIAL-NOS

Misma L3VPN que [MPLS-EMPRESARIAL](../MPLS-EMPRESARIAL/README.md), con los ocho routers en MikroTik CHR 7.24.5 en lugar de FRR. Las dos empresas siguen usando las mismas direcciones de LAN. Un corte del camino principal mueve el pedido al respaldo sin mezclar las empresas.

Este laboratorio no sustituye al de FRR. Aquel se llama `mpls-empresa`, usa la gestión `172.20.21.0/24` y Grafana en `127.0.0.1:3000`. Este se llama `mpls-nos`, usa `172.20.22.0/24` y Grafana en `127.0.0.1:3001`. Los dos pueden estar encendidos a la vez.

| Documento | Para qué abrirlo |
| --- | --- |
| [GUIA_EJECUCION_Y_PRUEBAS.md](GUIA_EJECUCION_Y_PRUEBAS.md) | Despliegue, terminales, cada caso de prueba y el filtro de Wireshark |
| [docs/GUIA_EJECUCION_Y_PRUEBAS.md](docs/GUIA_EJECUCION_Y_PRUEBAS.md) | Cómo repetir lo ejecutado de SNMP, DHCP, NAT y el NMS, con enlaces a la guía de la raíz |
| [GLOSARIO_Y_EXPLICACION.md](GLOSARIO_Y_EXPLICACION.md) | Fundamentos, bytes de la trama, recorrido de un pedido, siglas y lectura de cada archivo |
| [docs/GLOSARIO.md](docs/GLOSARIO.md) | Siglas de este cierre, incluido SNMP, DHCP, NAT, Twilio y NMS |
| [docs/MANUAL_USUARIO.md](docs/MANUAL_USUARIO.md) | Cómo abrir el NMS y leer el mapa, los incidentes y Grafana |
| [docs/MANUAL_TECNICO.md](docs/MANUAL_TECNICO.md) | Sondeo, estados, SQLite, compose y scripts |
| [observabilidad/README.md](observabilidad/README.md) | De dónde sale cada cifra del tablero y cómo se regenera |
| [GUIA_NOS.md](GUIA_NOS.md) | Licencia gratuita, TCG, diferencias de métrica con FRR y la captura medida el 2026-12-03 |

## Qué demuestra

Una caja en la sucursal registra un pedido en el servidor de su propia empresa. La URL es la misma para A y para B (`http://10.20.20.10:8080/pedidos`). El operador no mezcla los pedidos porque cada empresa vive en una VRF distinta.

El recorrido normal de un pedido de A es **PC-A → CE1 → PE1 → P1 → P2 → PE2 → CE2 → SRV-A**.

| Tramo | Qué lleva el paquete |
| --- | --- |
| PC-A → CE1 → PE1 | IP. PE1 busca el destino en `CUST` |
| PE1 → P1 | Etiqueta de transporte y, debajo, la etiqueta VPN |
| P1 → P2 | Dos etiquetas. P1 cambia la externa (swap) y no lee la IP del cliente |
| P2 → PE2 | Solo la etiqueta VPN. P2 hizo PHP porque PE2 anuncia implicit-null |
| PE2 → CE2 → SRV-A | IP. PE2 entregó el paquete dentro de `CUST` |

P1 y P2 no tienen `10.10.10.0/24` ni `10.20.20.0/24` en su tabla global. Saben llegar a las loopbacks de los PE y conmutar la etiqueta de transporte.

## Topología

```mermaid
flowchart LR
  PCA["pc-a"] --- CE1["ce1"] --- PE1["pe1"]
  PCB["pc-b"] --- CEB1["ce-b1"] --- PE1
  PE1 ---|"costo 10"| P1["p · P1"]
  PE1 ---|"costo 60"| P2["p2"]
  P1 ---|"costo 10"| P2
  P1 ---|"costo 90"| PE2["pe2"]
  P2 ---|"costo 10"| PE2
  PE2 --- CE2["ce2"] --- SRVA["srv-a"]
  PE2 --- CEB2["ce-b2"] --- SRVB["srv-b"]
```

El costo es OSPF, configurado en los dos extremos del enlace. Con todos los enlaces arriba, PE1 llega a PE2 por P1 y P2. RouterOS suma además el costo 1 de la loopback, así que la métrica instalada es **31** (en FRR esa misma suma de enlaces se ve como 30). El atajo PE1–P2 queda en 71. El enlace directo P1–PE2 queda en 101.

| Nodo | Imagen | Papel | Gestión |
| --- | --- | --- | --- |
| `pc-a`, `pc-b` | `python:3.12-alpine` | Caja de la sucursal. Origen `10.10.10.10` | `.31` y `.32` |
| `srv-a`, `srv-b` | `python:3.12-alpine` | Servidor del centro de datos. Escucha en `10.20.20.10:8080` | `.33` y `.34` |
| `ce1`, `ce2` | `mikrotik/chr:7.24.5` | CE de la empresa A. eBGP, AS 65101 y 65102 | `.21` y `.22` |
| `ce-b1`, `ce-b2` | `mikrotik/chr:7.24.5` | CE de la empresa B. eBGP, AS 65201 y 65202 | `.23` y `.24` |
| `pe1`, `pe2` | `mikrotik/chr:7.24.5` | PE. Dos VRF cada uno | `.11` y `.13` |
| `p`, `p2` | `mikrotik/chr:7.24.5` | P1 y P2. OSPF y LDP, sin BGP | `.12` y `.14` |

Las direcciones de gestión son fijas en el YAML, todas en `172.20.22.0/24`. `eth0` del contenedor es `ether1` dentro de CHR y no entra en OSPF, LDP ni en las VRF. A partir de ahí, la veth `ethN` del contenedor es `ether(N+1)` en RouterOS. `netem` y Wireshark usan la veth. La explicación y Grafana citan el nombre `ether`.

La licencia que activa el CHR es la gratuita. Cada interfaz queda limitada a 1 Mbit/s de subida. Un pedido HTTP y un ping caben. Una prueba de caudal no sirve para comparar con FRR. En esta VM no hay KVM anidado, así que CHR corre con TCG.

## Dos empresas, las mismas IP

| Empresa y sede | Terminal | Gateway en el CE | Enlace CE–PE | VRF |
| --- | --- | --- | --- | --- |
| A, sucursal | `pc-a` `10.10.10.10/24` | `ce1` ether3 `10.10.10.1/24` | `192.168.1.0/31` | `CUST`, RT `65000:100`, RD `65000:1` |
| A, centro de datos | `srv-a` `10.20.20.10/24` | `ce2` ether3 `10.20.20.1/24` | `192.168.2.0/31` | `CUST` |
| B, sucursal | `pc-b` `10.10.10.10/24` | `ce-b1` ether3 `10.10.10.1/24` | `192.168.11.0/31` | `CUST_B`, RT `65000:200`, RD `65000:201` en PE1 |
| B, centro de datos | `srv-b` `10.20.20.10/24` | `ce-b2` ether3 `10.20.20.1/24` | `192.168.12.0/31` | `CUST_B`, RD `65000:202` en PE2 |

`srv-b` tiene además `10.202.20.10/32`. Solo la VRF de B aprende ese prefijo.

Las loopbacks del operador son PE1 `10.255.255.1/32`, P1 `10.255.255.2/32`, PE2 `10.255.255.3/32` y P2 `10.255.255.4/32`. La sesión MP-iBGP sigue entre las loopbacks de los PE, AS 65000. Los P no participan.

## Núcleo

| Enlace | YAML (ether) | veth para `netem` y captura | Costo OSPF | BFD |
| --- | --- | --- | --- | --- |
| PE1 — P1 | `pe1:ether3` — `p:ether2` | `pe1 eth2`, `p eth1` | 10 | sí |
| P1 — P2 | `p:ether4` — `p2:ether2` | `p eth3`, `p2 eth1` | 10 | sí |
| P2 — PE2 | `p2:ether3` — `pe2:ether4` | `p2 eth2`, `pe2 eth3` | 10 | sí |
| PE1 — P2 | `pe1:ether4` — `p2:ether4` | `pe1 eth3`, `p2 eth3` | 60 | no |
| P1 — PE2 | `p:ether3` — `pe2:ether2` | `p eth2`, `pe2 eth1` | 90 | no |

| Evento | Camino PE1 → PE2 | Métrica RouterOS | Siguiente salto |
| --- | --- | --- | --- |
| Normal | PE1 → P1 → P2 → PE2 | 31 | `10.0.12.1` por ether3 |
| Cae P1–P2 o PE1–P1 | PE1 → P2 → PE2 | 71 | `10.0.14.1` por ether4 |
| Cae P2–PE2 | PE1 → P1 → PE2 | 101 | `10.0.12.1` por ether3 |
| Cae un enlace que no está en el camino | PE1 → P1 → P2 → PE2 | 31 | `10.0.12.1` por ether3 |

PE1 solo instala el primer salto. P1–P2 y P2–PE2, en el camino principal, se infieren con ese salto y la topología. El mapa los pinta en azul claro y los marca como inferidos.

## Cómo ejecutarlo

```bash
cd /home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS
containerlab deploy -t mpls-nos.clab.yml
docker compose -f observabilidad/compose.yml up -d
```

Containerlab vuelve cuando los contenedores existen, antes de que CHR termine de importar la configuración. Hay que esperar en los ocho logs la frase `RouterOS ready`. El segundo comando publica Grafana en <http://127.0.0.1:3001>. No hace falta para que la VPN reenvíe tráfico.

El paso a paso de cada prueba, las terminales y los filtros de Wireshark están en [GUIA_EJECUCION_Y_PRUEBAS.md](GUIA_EJECUCION_Y_PRUEBAS.md).

Para apagar, sin tocar el laboratorio FRR:

```bash
docker compose -f observabilidad/compose.yml down
containerlab destroy -t mpls-nos.clab.yml --cleanup
```

Ese par de comandos no baja el NMS. El apagado completo de este laboratorio, sin `prune` y sin tocar `clab-mpls-empresa-*`, es `scripts/destruir-mpls-nos.sh`.

## NMS, DHCP y NAT

Sobre la misma VPN hay un sistema de gestión (NMS) en Python, DHCP en los cuatro CE y NAT de sucursal hacia un nodo `inet`. El laboratorio FRR no entra en esas pruebas.

El NMS sondea por SNMP los ocho CHR. La comunidad es `mpls-ro`, de solo lectura, y solo acepta origen `172.20.22.0/24`. La interfaz Dash escucha en `127.0.0.1:8050`. El contenedor se une a la red externa `mpls-nos-mgmt` y no monta el socket de Docker. Grafana sigue en `127.0.0.1:3001`.

Los clientes reciben por DHCP la misma dirección que antes era estática, por reserva de MAC. La ruta por defecto del contenedor sigue en `eth0` hacia `172.20.22.1`. `ce1` traduce hacia `203.0.113.0/24` y `ce-b1` hacia `198.51.100.0/24`, solo si el tráfico sale por `ether4`. Ese prefijo no entra en la VPN. `inet` no reenvía entre sus dos interfaces.

### Desplegar

Desde este árbol, si el laboratorio vivo pertenece a otro `mpls-nos.clab.yml`, primero `scripts/destruir-mpls-nos.sh`. Si ya está sano y desplegado desde este archivo, no hace falta volver a crear los CHR: basta con arrancar el NMS.

```bash
cd /home/oliverx25/MPLS-NETWORK-MANAGEMENT/MPLS-EMPRESARIAL-NOS
bash scripts/verificar-prerrequisitos.sh
bash scripts/desplegar-mpls-nos.sh
```

`desplegar-mpls-nos.sh` hace `containerlab deploy`, espera `RouterOS ready` en los ocho CHR, levanta `observabilidad/compose.yml` y después `docker compose -f nms/compose.yml up -d --build`. El 2026-12-07, con los CHR ya sanos, solo se ejecutó el compose del NMS. No se redesplegó el laboratorio.

### Abrir el NMS por el reenvío SSH de Cursor

El proceso publica `127.0.0.1:8050` en la máquina donde corre Docker. Un navegador en esa misma máquina abre <http://127.0.0.1:8050>.

Si Cursor está conectado por SSH a esa máquina, el puerto hay que traerlo al equipo local:

1. En el panel de puertos de Cursor, reenviar `8050` (el destino remoto es `127.0.0.1:8050`).
2. O, desde una terminal local: `ssh -L 8050:127.0.0.1:8050 usuario@servidor`.
3. Abrir <http://127.0.0.1:8050> en el navegador local.

Grafana, del mismo modo, es <http://127.0.0.1:3001>. El enlace «Grafana» de la barra del NMS apunta ahí. El mapa de Grafana de esta corrida no incluye `inet`: no se regeneró la topología del tablero. El health de Grafana sí respondió.

### WhatsApp

El aviso sale por la API oficial de Meta (WhatsApp Cloud API) y está separado del registro del incidente. CallMeBot dejó de ser el proveedor principal porque alcanzó su límite diario. Sigue en el código como alternativa, igual que Twilio, y no se usa de respaldo mientras `WHATSAPP_PROVIDER=meta`.

Si `WHATSAPP_PROVIDER` está vacío, se conserva el comportamiento anterior: CallMeBot cuando hay apikey y teléfono. Con `WHATSAPP_ENABLED` distinto de `true` no se envía nada. Un HTTP 200 de Meta con `wamid` significa que la solicitud fue aceptada, no que el teléfono ya la recibió.

Las variables viven en `nms/.env` (no se versiona): `WHATSAPP_ENABLED`, `WHATSAPP_PROVIDER`, `META_API_VERSION`, `META_PHONE_NUMBER_ID`, `META_WABA_ID`, `META_ACCESS_TOKEN` y `META_WHATSAPP_TO`. El token temporal de la app caduca. El número destino tiene que estar autorizado en la app de prueba. Los mensajes `type=text` solo salen dentro de la ventana de 24 horas. El detalle y el comando de prueba están en [docs/MANUAL_USUARIO.md](docs/MANUAL_USUARIO.md). Referencia: [WhatsApp Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started).

### Pruebas, problemas y limitaciones

| Tema | Dónde está lo medido |
| --- | --- |
| Línea base MPLS anterior al cambio | [docs/AUDITORIA_INICIAL.md](docs/AUDITORIA_INICIAL.md) |
| SNMP, DHCP, NAT y el redespliegue | [docs/PRUEBAS_INFRA.md](docs/PRUEBAS_INFRA.md) |
| NMS contra el laboratorio vivo | [docs/PRUEBAS_NMS.md](docs/PRUEBAS_NMS.md) |
| Matriz y lo que sigue pendiente | [docs/MATRIZ_PRUEBAS.md](docs/MATRIZ_PRUEBAS.md) |

Problemas encontrados y cómo quedaron:

- `sudo apt-get install snmp` pide contraseña. `snmpget` y `snmpwalk` corrieron en un contenedor efímero Net-SNMP 5.9.5.2 con `--network host`, ya borrado. El agente sigue siendo el de RouterOS.
- El primer arranque del NMS falló: el YAML real declara algunos extremos como mapa (`node` / `interface`) para fijar la MAC, y el inventario solo partía la cadena `nodo:interfaz`. Se aceptan las dos formas. Tras reconstruir la imagen, la interfaz respondió.
- La ventana corta de `scripts/simular-falla-pe1-ether3.sh` no daba para las tres muestras del incidente. `ESPERA_CAIDA` alarga esa espera. El valor por defecto sigue en 0. El `trap` restaura `ether3` aunque el script falle.
- No hay `pandoc` ni `weasyprint` en el anfitrión. El reporte queda en Markdown, sin PDF.

Limitaciones que se mantienen: no hay SNMPv3, traps ni SNMP SET. La renovación DHCP capturada es la de `SIGUSR1`, no el T1 espontáneo de 300 s. El paquete `snmp` del anfitrión no está instalado. El mapa de Grafana no dibuja `inet`. Meta no confirma la entrega al teléfono (no hay webhook) y el texto libre caduca fuera de la ventana de 24 horas. El token temporal hay que renovarlo.

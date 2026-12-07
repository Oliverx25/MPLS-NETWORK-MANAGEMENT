# MPLS-EMPRESARIAL-NOS

Misma L3VPN que [MPLS-EMPRESARIAL](../MPLS-EMPRESARIAL/README.md), con los ocho routers en MikroTik CHR 7.24.5 en lugar de FRR. Las dos empresas siguen usando las mismas direcciones de LAN. Un corte del camino principal mueve el pedido al respaldo sin mezclar las empresas.

Este laboratorio no sustituye al de FRR. Aquel se llama `mpls-empresa`, usa la gestión `172.20.21.0/24` y Grafana en `127.0.0.1:3000`. Este se llama `mpls-nos`, usa `172.20.22.0/24` y Grafana en `127.0.0.1:3001`. Los dos pueden estar encendidos a la vez.

| Documento | Para qué abrirlo |
| --- | --- |
| [GUIA_EJECUCION_Y_PRUEBAS.md](GUIA_EJECUCION_Y_PRUEBAS.md) | Despliegue, terminales, cada caso de prueba y el filtro de Wireshark |
| [GLOSARIO_Y_EXPLICACION.md](GLOSARIO_Y_EXPLICACION.md) | Fundamentos, bytes de la trama, recorrido de un pedido, siglas y lectura de cada archivo |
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

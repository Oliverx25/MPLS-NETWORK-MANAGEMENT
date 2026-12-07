# Filtros de captura

En el núcleo el paquete del cliente va dentro de MPLS. En el acceso (PC–CE–PE) va en IP, sin etiquetas. La interfaz que hay que abrir es la veth `ethN` del contenedor: `ethN` es `ether(N+1)` en RouterOS. `ether1` / `eth0` es solo gestión.

Los comandos de esta página se ejecutan desde `MPLS-EMPRESARIAL-NOS`. Genera el tráfico de A o de B cuando las capturas ya estén escuchando:

```bash
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
```

La veth de datos vive en el netns del CHR. La captura que funciona une `dumpcap` a ese netns:

```bash
mkdir -p /tmp/capturas-nos
docker run --rm --network container:clab-mpls-nos-NODO \
  --cap-add NET_RAW --cap-add NET_ADMIN \
  -v /tmp/capturas-nos:/capturas \
  ghcr.io/srl-labs/wireshark-vnc-docker \
  dumpcap -i IFACE -c 80 -f 'FILTRO_BPF' -w /capturas/NOMBRE.pcapng
```

`-c 80` corta sola después de 80 tramas. Sin `-c`, paras con Ctrl+C cuando el `salud` haya respondido. `FILTRO_BPF` es el filtro de captura. El filtro de la barra de Wireshark se pone después, al abrir el archivo.

## Pedido de la empresa A, camino principal

Con todos los enlaces arriba el camino es PE1 → P1 → P2 → PE2 (métrica 31).

| Qué ves | Nodo | Interfaz | Filtro de captura (`dumpcap -f`) | Filtro de visualización |
| --- | --- | --- | --- | --- |
| LAN, sin MPLS | ce1 | `eth2` (ether3 hacia pc-a) | `tcp port 8080` | `ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.port == 8080` |
| Acceso, sin MPLS | pe1 | `eth1` (ether2 hacia ce1) | `tcp port 8080` | el mismo |
| Push: transporte + VPN | pe1 | `eth2` (ether3 hacia p) | `ether proto 0x8847` | `mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.port == 8080` |
| Swap de la etiqueta externa | p | `eth3` (ether4 hacia p2) | `ether proto 0x8847` | el mismo |
| PHP: solo queda la VPN | p2 | `eth2` (ether3 hacia pe2) | `ether proto 0x8847` | el mismo |
| Salida hacia el CE, sin MPLS | pe2 | `eth2` (ether3 hacia ce2) | `tcp port 8080` | `ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.port == 8080` |
| Llega al servidor | ce2 | `eth2` (ether3 hacia srv-a) | `tcp port 8080` | el mismo |

Solo el SYN de ida, en las tres capturas del núcleo:

```text
mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.flags.syn == 1 && tcp.flags.ack == 0
```

La vuelta (`10.20.20.10 → 10.10.10.10`) usa las mismas interfaces. En el núcleo el filtro pasa a `ip.src == 10.20.20.10 && ip.dst == 10.10.10.10`.

`ether proto 0x8847` se queda con MPLS unicast y deja fuera OSPF, BFD y la gestión `172.20.22.0/24`. En el acceso no uses `mpls`: ahí no hay etiquetas.

Las etiquetas las asigna LDP en cada arranque. En la corrida del 2026-12-03 la ida llevaba transporte 19 y VPN 16 en `pe1 eth2`, P1 cambiaba la externa a 20, y P2 entregaba solo la 16. En otro despliegue los números cambian; tienen que coincidir con `/mpls/forwarding-table` y con la tabla de ruta de Grafana.

## Empresa B

El núcleo es el mismo (`pe1 eth2`, `p eth3`, `p2 eth2`) y la etiqueta de transporte también. Cambian el acceso y la etiqueta VPN.

| Tramo | Nodo | Interfaz |
| --- | --- | --- |
| LAN B | ce-b1 | `eth2` |
| Acceso B hacia PE1 | pe1 | `eth4` (ether5) |
| Salida de PE2 hacia el CE de B | pe2 | `eth4` (ether5) |
| Llega a srv-b | ce-b2 | `eth2` |

El filtro de visualización es el mismo: las dos empresas usan `10.10.10.10` y `10.20.20.10`. Para ver que A no llega al prefijo exclusivo de B, captura `pe1 eth1` y filtra `ip.src == 10.10.10.10 && ip.dst == 10.202.20.10`. El intento se ve; no hay respuesta del servidor de B.

## Plano de control

| Qué quieres ver | Dónde | Filtro de visualización |
| --- | --- | --- |
| OSPF | pe1 `eth2` (hacia p) | `ospf` |
| BFD de P1–P2 | p `eth3` | `bfd` o `udp.port == 3784` |
| LDP | cualquier enlace del núcleo (`pe1 eth2`, `p eth3`, `p2 eth2`) | `udp.port == 646 \|\| tcp.port == 646` |
| eBGP PE–CE de A | pe1 `eth1` | `tcp.port == 179` |
| eBGP PE–CE de B | pe1 `eth4` | `tcp.port == 179` |
| ARP del enlace | la veth de ese cable | `arp` |

La sesión VPNv4 entre PE1 (`10.255.255.1`) y PE2 (`10.255.255.3`) viaja por el núcleo, así que en `pe1 eth2` el BGP queda dentro de MPLS: captura con `ether proto 0x8847` y visualiza con `tcp.port == 179`.

## Shell: mover el LSP que OSPF y LDP ya calcularon

OSPF tiene los tres caminos hacia la loopback de PE2 (`10.255.255.3/32`) y deja instalado solo el de menor costo. LDP ya intercambió la etiqueta de transporte de esa FEC con cada vecino. Al cortar un enlace del núcleo, PE1 no espera un cálculo nuevo de etiquetas: pasa al siguiente salto que OSPF ya tenía, con la etiqueta que ese vecino ya anunció.

| Enlaces arriba | Camino | Métrica | Salida de PE1 | Dónde se ve el cambio en Wireshark |
| --- | --- | --- | --- | --- |
| Todos | PE1 → P1 → P2 → PE2 | 31 | `10.0.12.1` ether3 (`pe1 eth2`) | SYN en `pe1 eth2`, swap en `p eth3`, PHP en `p2 eth2` |
| Cae P1–P2 o PE1–P1 | PE1 → P2 → PE2 | 71 | `10.0.14.1` ether4 (`pe1 eth3`) | El SYN desaparece de `pe1 eth2` y sale por `pe1 eth3` |
| Cae P2–PE2 | PE1 → P1 → PE2 | 101 | `10.0.12.1` ether3 (`pe1 eth2`) | PE1 sigue saliendo por `eth2`. El swap deja `p eth3` y pasa a `p eth2` |
| Cae PE1–P2 o P1–PE2 | Sigue el principal | 31 | `10.0.12.1` ether3 | Esos enlaces no llevan el camino activo |

Un corte a la vez. La pérdida va en los dos extremos del cable y se retira en los dos, aunque la comprobación falle. Antes del siguiente corte la métrica de PE1 tiene que haber vuelto a 31. BFD (unos 1 s) cubre los tres enlaces de costo 10. PE1–P2 y P1–PE2 esperan el dead interval de OSPF, unos 40 s.

Lee el salto activo y la etiqueta de transporte antes de cortar, y otra vez cuando la métrica haya cambiado. El número de etiqueta tiene que ser el de la captura:

```bash
ros 172.20.22.11 /rest/routing/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("dst-address")=="10.255.255.3/32" and f.get("routing-table")=="main" and f.get("active")=="true":
        print(f.get("gateway"), f.get("ospf.metric"))
'
ros 172.20.22.11 /rest/mpls/forwarding-table | python3 -m json.tool
```

Arranca las capturas del núcleo (filtro de captura `ether proto 0x8847`) y, en el corte de métrica 71, añade `pe1 eth3`. Genera el pedido con el `salud` de arriba. En Wireshark:

```text
mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.flags.syn == 1 && tcp.flags.ack == 0
```

### Pasar al respaldo (métrica 71): cortar P1–P2

P1 ether4 es `p eth3`. P2 ether2 es `p2 eth1`. BFD lo retira en torno a 1 s. El SYN de A sale por `pe1 eth3` (ether4 hacia P2) y no por `pe1 eth2`.

```bash
containerlab tools netem set -t mpls-nos.clab.yml -n p  -i eth3 --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n p2 -i eth1 --loss 100
```

Cuando hayas visto la métrica 71 y el SYN en `pe1 eth3`:

```bash
containerlab tools netem reset -t mpls-nos.clab.yml -n p  -i eth3
containerlab tools netem reset -t mpls-nos.clab.yml -n p2 -i eth1
```

El mismo respaldo se obtiene cortando PE1–P1 (`pe1 eth2` y `p eth1`), también con BFD:

```bash
containerlab tools netem set -t mpls-nos.clab.yml -n pe1 -i eth2 --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n p   -i eth1 --loss 100
containerlab tools netem reset -t mpls-nos.clab.yml -n pe1 -i eth2
containerlab tools netem reset -t mpls-nos.clab.yml -n p   -i eth1
```

### Pasar al otro camino (métrica 101): cortar P2–PE2

P2 ether3 es `p2 eth2`. PE2 ether4 es `pe2 eth3`. PE1 sigue anunciando el salto `10.0.12.1` por ether3, así que `pe1 eth2` no cambia de interfaz: cambia la etiqueta de transporte, porque el siguiente salto interno ya no es P2. Captura `p eth3` (hacia P2, tiene que quedar vacío de ese SYN) y `p eth2` (ether3 hacia PE2, ahí aparece el MPLS).

```bash
containerlab tools netem set -t mpls-nos.clab.yml -n p2  -i eth2 --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n pe2 -i eth3 --loss 100
```

Restaura y espera la métrica 31:

```bash
containerlab tools netem reset -t mpls-nos.clab.yml -n p2  -i eth2
containerlab tools netem reset -t mpls-nos.clab.yml -n pe2 -i eth3
```

### Enlaces que no mueven el LSP activo

Cortarlos demuestra que OSPF los tiene y que no son el camino de costo 31. La métrica se queda en 31 y el SYN sigue saliendo por `pe1 eth2`. PE1–P2 no tiene BFD: espera unos 40 s para ver el vecino caído.

```bash
# PE1–P2 (costo 60). No está en el camino principal.
containerlab tools netem set -t mpls-nos.clab.yml -n pe1 -i eth3 --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n p2  -i eth3 --loss 100
containerlab tools netem reset -t mpls-nos.clab.yml -n pe1 -i eth3
containerlab tools netem reset -t mpls-nos.clab.yml -n p2  -i eth3

# P1–PE2 (costo 90). Tampoco está en el camino principal.
containerlab tools netem set -t mpls-nos.clab.yml -n p   -i eth2 --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n pe2 -i eth1 --loss 100
containerlab tools netem reset -t mpls-nos.clab.yml -n p   -i eth2
containerlab tools netem reset -t mpls-nos.clab.yml -n pe2 -i eth1
```

Comprueba que no quedó pérdida en una veth:

```bash
docker exec clab-mpls-nos-p  tc qdisc show
docker exec clab-mpls-nos-p2 tc qdisc show
```

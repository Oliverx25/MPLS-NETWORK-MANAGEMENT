# Variante con RouterOS CHR

Esta carpeta deja intacto `MPLS-EMPRESARIAL/`. El laboratorio de referencia FRR sigue llamándose `mpls-empresa`, con gestión `172.20.21.0/24` y Grafana en `127.0.0.1:3000`. Esta variante se llama `mpls-nos`, usa `172.20.22.0/24` y publica Grafana en `127.0.0.1:3001`.

El uso diario está en los otros documentos de esta carpeta. Este archivo guarda lo que solo aplica a CHR: licencia, TCG, la correspondencia ether/veth, el temporizador BFD que no se pudo copiar y las cifras medidas el 2026-12-03.

| Documento | Contenido |
| --- | --- |
| [README.md](README.md) | Topología, empresas y cómo levantarlo |
| [GUIA_EJECUCION_Y_PRUEBAS.md](GUIA_EJECUCION_Y_PRUEBAS.md) | Terminales, casos CP-01 a CP-16 y filtros de Wireshark |
| [GLOSARIO_Y_EXPLICACION.md](GLOSARIO_Y_EXPLICACION.md) | Fundamentos, trama, glosario y lectura de los archivos |
| [observabilidad/README.md](observabilidad/README.md) | Tablero, clics, métricas y regeneración |

Nokia SR OS no está en esta VM: no hay imagen `nokia_srsim` ni un archivo de licencia. No se inventó ninguna. Los ocho routers son MikroTik CHR, kind `mikrotik_chr`, imagen `mikrotik/chr:7.24.5`. Containerlab 0.83.0 arranca ese kind como contenedor con QEMU dentro. Aquí no existe `/dev/kvm` (el invitado KVM no expone `vmx` ni `svm`), así que CHR corre con TCG. Arrancó igual.

## Licencia y límite de velocidad

La licencia que activa el CHR es la gratuita. El nivel leído por REST es `free`. En la tabla oficial de Cloud Hosted Router, ese nivel deja el resto de funciones y limita la subida de cada interfaz a 1 Mbit/s. Un pedido HTTP y un ping caben en ese tope. Una prueba de caudal no sirve para comparar con FRR. El identificador de sistema cambia en cada disco y no se guarda en Git. Tampoco hay `license.txt`.

La API usa el usuario que publica Containerlab para este kind (`admin` / `admin`). Se puede sustituir con `ROS_USUARIO` y `ROS_CLAVE` antes de levantar el colector. No es una licencia.

## Qué se conservó

| Dato | Valor |
| --- | --- |
| Loopbacks | PE1 `10.255.255.1`, P1 `10.255.255.2`, PE2 `10.255.255.3`, P2 `10.255.255.4` |
| AS del núcleo | 65000 |
| CE | 65101, 65102, 65201, 65202 |
| VRF CUST | RT `65000:100`, RD `65000:1` en los dos PE |
| VRF CUST_B | RT `65000:200`, RD `65000:201` en PE1 y `65000:202` en PE2 |
| LAN solapadas | `10.10.10.0/24` y `10.20.20.0/24` en las dos empresas |
| Prefijo solo de B | `10.202.20.10/32` |
| Costos de enlace | 10, 10, 10 en el principal; 60 en PE1–P2; 90 en P1–PE2 |
| Transporte | LDP. El salto BGP se fuerza a la loopback del PE |

RouterOS suma el costo 1 de la loopback. Hacia `10.255.255.3/32`, PE1 instala:

| Camino | Salto | Puerto | Métrica RouterOS | Métrica FRR |
| --- | --- | --- | --- | --- |
| PE1 → P1 → P2 → PE2 | `10.0.12.1` | ether3 | 31 | 30 |
| PE1 → P2 → PE2 | `10.0.14.1` | ether4 | 71 | 70 |
| PE1 → P1 → PE2 | `10.0.12.1` | ether3 | 101 | 100 |

El orden de preferencia es el mismo. El colector usa 31, 71 y 101. Una métrica 101 por ether3 se clasifica como otro camino, no como principal.

P1 y P2 no tienen BGP ni VRF. En P1 no aparece `10.10.10.0/24`, `10.20.20.0/24` ni `10.202.20.10/32`.

## Puertos

En el YAML el extremo de un CHR es el nombre de RouterOS (`ether2`…). Containerlab crea en el contenedor una veth `ethN`. La gestión es `eth0` = `ether1` y no se usa como enlace de clientes. A partir de ahí, `ethN` del contenedor es `ether(N+1)` dentro de RouterOS.

| YAML | veth | Vecino | Direcciones |
| --- | --- | --- | --- |
| `pc-a:eth1` — `ce1:ether3` | ce1 `eth2` | LAN A | `10.10.10.10/24` — `10.10.10.1/24` |
| `ce1:ether2` — `pe1:ether2` | `eth1` — `eth1` | acceso A | `192.168.1.1/31` — `192.168.1.0/31` |
| `pe1:ether3` — `p:ether2` | `eth2` — `eth1` | núcleo, costo 10, BFD | `10.0.12.0/31` — `10.0.12.1/31` |
| `pe1:ether4` — `p2:ether4` | `eth3` — `eth3` | atajo, costo 60 | `10.0.14.0/31` — `10.0.14.1/31` |
| `p:ether4` — `p2:ether2` | `eth3` — `eth1` | núcleo, costo 10, BFD | `10.0.24.0/31` — `10.0.24.1/31` |
| `p:ether3` — `pe2:ether2` | `eth2` — `eth1` | respaldo lejano, costo 90 | `10.0.23.0/31` — `10.0.23.1/31` |
| `p2:ether3` — `pe2:ether4` | `eth2` — `eth3` | núcleo, costo 10, BFD | `10.0.43.0/31` — `10.0.43.1/31` |
| `pe2:ether3` — `ce2:ether2` | `eth2` — `eth1` | acceso A | `192.168.2.0/31` — `192.168.2.1/31` |
| `ce2:ether3` — `srv-a:eth1` | ce2 `eth2` | centro A | `10.20.20.1/24` — `10.20.20.10/24` |
| `pc-b:eth1` — `ce-b1:ether3` | ce-b1 `eth2` | LAN B | `10.10.10.10/24` — `10.10.10.1/24` |
| `ce-b1:ether2` — `pe1:ether5` | `eth1` — `eth4` | acceso B | `192.168.11.1/31` — `192.168.11.0/31` |
| `pe2:ether5` — `ce-b2:ether2` | `eth4` — `eth1` | acceso B | `192.168.12.0/31` — `192.168.12.1/31` |
| `ce-b2:ether3` — `srv-b:eth1` | ce-b2 `eth2` | centro B | `10.20.20.1/24` — `10.20.20.10/24` |

TopoViewer lee la topología ya desplegada y muestra la veth (`ethN`), no el nombre `ether`. La columna YAML es el puerto que hay que citar al explicar la captura.

`netem` actúa sobre la veth. El corte P1–P2 es `-n p -i eth3` y `-n p2 -i eth1`, que son ether4 de P1 y ether2 de P2.

## MTU y BFD

El enlace de Containerlab queda con MTU 1600. Dentro de CHR, `actual-mtu` de ethernet sigue en 1500. El ping de 64 bytes y el HTTP cupieron. Dos etiquetas MPLS son 8 bytes: la veth de 1600 los admite cuando el IP del cliente no llena los 1500. No se midió un datagrama IP de 1500 bytes.

BFD queda solo en los tres enlaces de costo 10. La sesión P1–P2, leída en RouterOS 7.24.5, negocia `desired-tx` 200 ms, `required-min-rx` 200 ms, multiplicador 5 y hold 1 s. El objeto `/routing/bfd/configuration` de esta versión solo admite interfaces: no tiene intervalo, así que no se reprodujo el temporizador 300 ms × 3 de FRR. OSPF lleva `use-bfd=yes` en esas plantillas y la sesión sube con el vecino.

## Desplegar

No apaga el laboratorio FRR.

```bash
cd ~/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS
containerlab deploy -t mpls-nos.clab.yml
```

Containerlab vuelve cuando los contenedores existen, antes de que CHR termine de importar. Hay que esperar en los ocho logs la frase `RouterOS ready`. Si aparece `startup config import FAILED`, el resto del `.rsc` no se aplicó: se corrige el archivo y se recrea solo esta topología.

```bash
containerlab destroy -t mpls-nos.clab.yml --cleanup
containerlab deploy -t mpls-nos.clab.yml
```

Las aplicaciones `pc-a`, `pc-b`, `srv-a` y `srv-b` reutilizan `../MPLS-EMPRESARIAL/apps/pedidos` y `arranque.sh`. Ese arranque no se usa en los CHR.

```bash
cd observabilidad
docker compose up -d
```

Grafana anónimo, solo lectura: <http://127.0.0.1:3001>. Los tres tableros son Operación, Detalle de protocolos y Recursos de la VM. Prometheus no se publica al anfitrión; Grafana lo consulta en la red de Compose.

## Verificar

El paso a paso, con la terminal de cada comando y el filtro de Wireshark, está en [GUIA_EJECUCION_Y_PRUEBAS.md](GUIA_EJECUCION_Y_PRUEBAS.md). Los cuatro atajos, todos desde esta carpeta:

```bash
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
python3 scripts/prefijo-no-autorizado.py
python3 scripts/ensayo-bfd.py 3
```

`ensayo-bfd.py` restaura `netem` y `use-bfd` aunque una medición falle. Una muestra del colector, sin el ciclo de 15 s:

```bash
python3 observabilidad/colector/colector.py --una-vez
python3 observabilidad/colector/pruebas.py
```

## Apagar

```bash
cd ~/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS
docker compose -f observabilidad/compose.yml down
containerlab destroy -t mpls-nos.clab.yml
```

El segundo comando no toca `mpls-empresa` ni el Grafana del puerto 3000.

## Captura de etiquetas

El procedimiento, con una terminal por interfaz y el filtro de visualización, es el caso CP-10 de [GUIA_EJECUCION_Y_PRUEBAS.md](GUIA_EJECUCION_Y_PRUEBAS.md). La veth de datos vive en el netns del CHR. En este anfitrión `tcpdump` no tiene capacidades para abrirla desde fuera. La captura que funcionó usa `dumpcap` de `ghcr.io/srl-labs/wireshark-vnc-docker` unido al netns, con filtro de captura `ether proto 0x8847`, y luego `tcpdump -r` o Wireshark en el anfitrión.

Tráfico de ida, `10.10.10.10 → 10.20.20.10`, camino principal, medido el 2026-12-03:

| Dónde | Qué se ve |
| --- | --- |
| PE1 `eth2` (ether3 hacia P1) | Push: etiqueta 19, TTL 62, y etiqueta 16 con S=1, TTL 62 |
| P1 `eth3` (ether4 hacia P2) | Swap: la externa pasa de 19 a 20, TTL 61. La VPN 16 no cambia |
| P2 `eth2` (ether3 hacia PE2) | PHP: solo queda la etiqueta 16 con S=1 |

La dirección de la trama es `10.0.12.0` / `10.0.12.1` en el primer tramo, no la gestión `172.20.22.0/24`. En la vuelta, P2 impone transporte y PE1 recibe solo la VPN: P1 hace PHP del retorno. La tabla de reenvío de PE1 coincide: para `10.255.255.3` la salida es la etiqueta 19 por `10.0.12.1`. P1 cambia 19 por 20. P2 entrega `impl-null`.

Esas etiquetas las asigna esta imagen. El tablero las lee de la FIB en cada muestra. No están fijas en el JSON de Grafana.

## Tableros

Cómo se lee cada clic, qué tramo es inferido y cómo se regeneran los JSON está en [observabilidad/README.md](observabilidad/README.md). El colector habla REST con `172.20.22.11–14`. Los contadores RX/TX salen de una sola veth por enlace del núcleo: PE1 `eth2` y `eth3`, P1 `eth2` y `eth3`, P2 `eth2`. No se suma el otro extremo.

RouterOS 7.24.5 no publica el tiempo en estado de LDP. Esa celda dice «Sin dato». No se rellena con cifras del laboratorio FRR. «Observado al menos desde» es el reloj de este colector. «Caído» es un vecino que responde y no está operativo. «Vecino ausente» es una consulta completa que ya no lo lista. «Sin datos» es una consulta fallida o una muestra con más de 50 s.

La memoria de la VM en el tercer tablero es la del invitado entero. Con el laboratorio FRR encendido, esa cifra lo incluye.

La resolución de Grafana es de 15 s. El cambio de ruta con BFD tardó 1860 ms, 4665 ms y 2425 ms en tres cortes. Esa cifra es el reloj del ensayo, no un punto del gráfico. Sin BFD, y solo después de volver a ver la adyacencia Full, el mismo corte tardó 31191 ms. Un primer intento de 304 ms no vale: apagar `use-bfd` tira la adyacencia y la ruta ya estaba en el respaldo antes del `netem`.

En los tres cortes con BFD, el `salud` de A devolvió 200 cuando la métrica ya era 71. Durante la ventana de ping de 5 s se perdieron paquetes (28 %, 84 % y 44 %), porque el sondeo siguió mientras el enlace estaba en pérdida total. Con el respaldo instalado y sin BFD, el `salud` también devolvió 200.

## Evolución posible: SR-MPLS

Esta entrega transporta la VPN con LDP. RouterOS 7 también puede anunciar segmentos y resolver el salto BGP sobre un túnel SR-MPLS, sin sesiones LDP. No está configurado. Para comparar después haría falta otra topología: mismos PE, mismas VRF y los mismos RT, con la etiqueta de transporte salida de la FIB de segmentos en lugar de la de LDP. Hasta entonces el plano de datos de referencia es el de las etiquetas 19, 20 y 16 de esta guía.

## Qué quedó fuera

No hay imagen ni licencia de Nokia, así que no hay VPRN ni gNMI. No hay KVM anidado: el piloto y los ocho CHR corrieron en TCG, con más CPU de la que usaría KVM. La licencia gratuita impide medir caudal por encima de 1 Mbit/s. El temporizador BFD de FRR no existe como propiedad en esta versión de CHR.

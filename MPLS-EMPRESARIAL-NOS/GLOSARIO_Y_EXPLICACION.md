# MPLS-EMPRESARIAL-NOS · Redes desde cero, glosario y archivos explicados

Una PC de sucursal crea un pedido en su centro de datos. Otra empresa usa exactamente las mismas IP. ¿Cómo consigue el operador que cada pedido llegue a su propio servidor, y qué cambia si cae un enlace?

Este documento explica la variante con MikroTik CHR 7.24.5. El laboratorio FRR, con la misma topología lógica, está en [MPLS-EMPRESARIAL](../MPLS-EMPRESARIAL/GLOSARIO_Y_EXPLICACION.md). Aquí cambian la consola, el nombre de las interfaces, la métrica (RouterOS suma el costo de la loopback) y el temporizador de BFD.

**Ruta de lectura.**

1. Para una primera explicación, lee [los fundamentos](#1-leer-una-red-por-primera-vez), [los protocolos](#2-qué-protocolos-preparan-el-viaje) y [los bytes](#3-anatomía-de-una-trama-byte-por-byte).
2. Sigue con [el recorrido de un pedido](#4-seguir-un-pedido-desde-la-pc-hasta-la-base-de-datos) y [qué pasa en un corte](#5-qué-pasa-cuando-cae-un-enlace).
3. Usa el [glosario](#6-glosario-de-consulta) mientras lees.
4. La [lectura de los archivos](#7-lectura-de-los-archivos) explica el YAML, los `.rsc` y los scripts.
5. La [observabilidad](#8-observabilidad-cómo-se-construye-cada-cifra) explica de dónde sale cada número de Grafana.

Para ejecutar las pruebas, usa la [guía de ejecución](GUIA_EJECUCION_Y_PRUEBAS.md).

## 1. Leer una red por primera vez

Una **sede** es un lugar donde hay equipos de una organización. Una **interfaz** es el punto por el que entra o sale información. Un **enlace** une dos interfaces. Aquí son virtuales (pares *veth*), pero se pueden capturar. Un **router** decide por qué interfaz continuar. Una **ruta** combina un conjunto de destinos, una salida y el vecino al que se entrega el siguiente tramo.

En `10.10.10.1/24`, los primeros 24 bits identifican la red. En un enlace punto a punto `192.168.1.0/31`, los dos extremos utilizables son `.0` y `.1`. Una ruta `/32` identifica una sola dirección. Una *loopback* mantiene la identidad del router aunque cambie el enlace por el que se llega a él.

**Tres planos.**

- Por **gestión** entras a la VM y, desde ahí, a cada CHR por SSH o por REST en `172.20.22.0/24`. Dentro del contenedor esa red es `eth0`. Dentro de RouterOS es `ether1`.
- Por el **plano de control** los routers aprenden destinos y etiquetas (OSPF, LDP, BGP, BFD).
- Por el **plano de datos** pasa el tráfico del cliente, por `eth1` en adelante del contenedor, que RouterOS llama `ether2` en adelante.

Un ping a la IP de gestión no recorre la VPN. Por eso el cliente de pedidos fija el origen `10.10.10.10`.

**Dos nombres para el mismo cable.** Containerlab crea la veth `ethN`. CHR numera `ether(N+1)` porque `ether1` ya es la gestión. `netem`, `dumpcap` y los contadores del colector usan `ethN`. La explicación, la FIB y Grafana usan `ether`. PE1 ether3, el salto del camino principal, es la veth `pe1 eth2`.

## 2. Qué protocolos preparan el viaje

| Protocolo | Qué pregunta resuelve | Dónde se ve en esta variante |
| --- | --- | --- |
| OSPFv2 | ¿Cómo llego a la loopback del otro PE? | `/routing/ospf/neighbor`. Área 0, red punto a punto, costo en los dos extremos. La loopback anuncia costo 1 y RouterOS lo suma: el camino de tres enlaces de costo 10 se instala como métrica 31 |
| BFD | ¿El vecino sigue ahí, ahora mismo? | `/routing/bfd/session`. En CHR 7.24.5 la sesión P1–P2 negocia 200 ms y multiplicador 5. El objeto de configuración solo admite la interfaz, así que no se reprodujo el 300 ms × 3 de FRR |
| LDP | ¿Qué etiqueta de transporte espera mi próximo salto para cada loopback? | `/mpls/ldp/neighbor` y `/mpls/forwarding-table`. Hello UDP/646 y sesión TCP/646 entre loopbacks. RouterOS no publica el uptime de la sesión |
| MP-iBGP VPNv4 | ¿Qué LAN hay detrás del PE remoto y con qué etiqueta de servicio? | `/routing/bgp/session` entre `10.255.255.1` y `10.255.255.3`, AS 65000. RD, RT y etiqueta VPN van en el anuncio, no en la trama de datos |
| eBGP PE–CE | ¿Qué LAN anuncia la sede y qué acepta el operador? | Una sesión por acceso, dentro de la VRF. El filtro de RouterOS deja pasar solo el prefijo contratado |
| MPLS | ¿Qué hago con la etiqueta que acabo de recibir? | Push en el PE de entrada, swap en P1, PHP en P2. EtherType `0x8847` |
| VRF | ¿En qué tabla busco este destino? | `CUST` para A y `CUST_B` para B. P1 y P2 no tienen ninguna |

La dependencia es la misma que en el laboratorio FRR. CE2 anuncia `10.20.20.0/24` a PE2. PE2 lo exporta a VPNv4 con RD `65000:1`, RT `65000:100` y una etiqueta VPN. PE1 lo importa en `CUST` y resuelve el salto BGP (la loopback de PE2) con OSPF y LDP. PE1 se lo anuncia a CE1. [OSPFv2](https://www.rfc-editor.org/rfc/rfc2328.html) · [LDP](https://www.rfc-editor.org/rfc/rfc5036.html) · [BGP/MPLS L3VPN](https://www.rfc-editor.org/rfc/rfc4364.html) · [BFD](https://www.rfc-editor.org/rfc/rfc5880.html)

## 3. Anatomía de una trama, byte por byte

Desplazamientos en decimal desde la MAC destino. Ethernet II sin VLAN, dos etiquetas y un IPv4 sin opciones.

| Bytes | Campo | Qué significa |
| --- | --- | --- |
| 0–5 | MAC destino | Interfaz del vecino que recibe esta trama |
| 6–11 | MAC origen | Interfaz que transmite en este enlace |
| 12–13 | EtherType | `0x8847` es MPLS unicast. En el acceso, `0x0800` es IPv4 |
| 14–17 | Primera entrada MPLS | Etiqueta de transporte, S=0 |
| 18–21 | Segunda entrada MPLS | Etiqueta VPN, S=1 |
| 22–41 | Cabecera IPv4 mínima | El primer byte suele ser `45` |
| 42 en adelante | TCP, UDP o ICMP | El puerto 8080 es el de la aplicación. No es una interfaz |

Cada entrada MPLS son 32 bits: 20 de etiqueta, 3 de TC, 1 de fondo de pila (S) y 8 de TTL. El valor reservado 3 (*implicit-null*) no viaja en los datos: es lo que PE2 anuncia para que P2 retire la etiqueta de transporte. En la captura del 2026-12-03 la ida llevaba transporte 19 y VPN 16 en la salida de PE1; P1 cambiaba la externa a 20; P2 entregaba solo la 16 con S=1. Esos números los asigna esta imagen y pueden cambiar. La FIB y el tablero tienen que contar la misma historia que el archivo.

El RD y el RT no ocupan bytes en la trama de datos. Solo existen en el UPDATE de BGP.

La veth de Containerlab queda con MTU 1600. Dentro de CHR, `actual-mtu` de ethernet sigue en 1500. Dos etiquetas son 8 bytes: un pedido pequeño cabe. No se midió un datagrama IP de 1500 bytes con las dos etiquetas.

### Paquetes de control en Wireshark

El filtro de **captura** (BPF, el de `dumpcap -f`) y el de **visualización** (el de la barra de Wireshark) no son el mismo. En el núcleo, MPLS tapa el IP, así que la captura usa `ether proto 0x8847` y el filtro de visualización se aplica al abrir el archivo.

| Filtro de visualización | Qué concluyes |
| --- | --- |
| `arp` | Se resolvió un vecino en ese enlace |
| `ospf` | Dos routers sincronizan el núcleo |
| `bfd` o `udp.port == 3784` | La sesión rápida está viva. En esta imagen los intervalos son de 200 ms |
| `udp.port == 646 \|\| tcp.port == 646` | Hello o sesión LDP. El Hello solo no alcanza para tener etiquetas |
| `tcp.port == 179` | Sesión BGP. En VPNv4, el UPDATE trae RD, etiqueta y RT |
| `mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.port == 8080` | El mismo segmento del pedido, con su pila de etiquetas |

## 4. Seguir un pedido desde la PC hasta la base de datos

Las dos PC tienen `10.10.10.10` y los dos servidores `10.20.20.10`, cada uno en su segmento. En PE1, ether2 entra en `CUST` y ether5 en `CUST_B`.

| Tramo de A, ida | veth que se captura | Encapsulación |
| --- | --- | --- |
| `pc-a eth1 → ce1 ether3` | `ce1 eth2` | Ethernet / IPv4 / TCP. La PC entrega a `10.10.10.1` |
| `ce1 ether2 → pe1 ether2` | `pe1 eth1` | Ethernet / IPv4 / TCP. PE1 sabe que es A porque el paquete entró por la interfaz de `CUST` |
| `pe1 ether3 → p ether2` | `pe1 eth2` | Transporte y VPN. PE1 impone las dos etiquetas |
| `p ether4 → p2 ether2` | `p eth3` | P1 hace swap de la externa. No lee la IP del cliente |
| `p2 ether3 → pe2 ether4` | `p2 eth2` | PHP. Queda la etiqueta VPN |
| `pe2 ether3 → ce2 ether2` | `pe2 eth2` | IPv4. La VPN le dice a PE2 que busque en `CUST` |
| `ce2 ether3 → srv-a eth1` | `ce2 eth2` | El servidor recibe en el puerto 8080 |

Para B cambian los CE, la VRF y la etiqueta VPN. El camino del núcleo y la etiqueta de transporte son los mismos.

**Del SYN al folio.** TCP abre con SYN, SYN+ACK y ACK. `POST /pedidos` lleva `Idempotency-Key`, `articulo` y `cantidad`. El servidor escribe en su SQLite y responde 201 si el pedido es nuevo, 200 si la clave ya existía, y 404 si el folio no es de esa empresa. La identidad la pone el servidor. La red decide a qué servidor se llega.

**Cómo se aísla B.** PE2 anuncia `10.20.20.0/24` dos veces en VPNv4: RD `65000:1` con RT `65000:100`, y RD `65000:202` con RT `65000:200`. PE1 importa cada una en su VRF. `10.202.20.10/32` solo lo anuncia el CE del centro de datos de B. Desde A, el paquete llega a PE1 y `CUST` no tiene ruta: PE1 responde *unreachable*. En la corrida del 2026-12-03 ese ICMP salió de `192.168.1.0`.

**Por qué el mapa marca tramos inferidos.** PE1 solo instala el primer salto (`10.0.12.1` por ether3, o `10.0.14.1` por ether4). P1—P2 y P2—PE2 no salen de la FIB de PE1. Se deducen de ese salto y de los cinco enlaces del YAML. El trazo claro del mapa es esa deducción, no una medición de P1.

## 5. Qué pasa cuando cae un enlace

Ejemplo: pérdida total en P1–P2, `netem` en `p eth3` y `p2 eth1` (ether4 de P1 y ether2 de P2).

1. **Detección.** BFD entre P1 y P2 deja de recibir paquetes. Con el temporizador negociado (200 ms × 5) la sesión cae en torno a un segundo. OSPF retira la adyacencia en los dos extremos.
2. **Nuevo camino.** PE1 elige `10.0.14.1` por ether4. La métrica pasa de 31 a 71. El tramo P2—PE2 se infiere: es el único enlace de costo 10 que le queda a P2 hacia PE2.
3. **LDP.** PE1 ya tenía la etiqueta que P2 anunció para llegar a PE2, así que cambia la etiqueta de transporte al cambiar la ruta. La sesión LDP P1–P2 cae después, cuando vencen los Hello.
4. **BGP.** La sesión VPNv4 entre loopbacks sigue arriba. Cambia cómo se llega al salto BGP, no el anuncio de la LAN.
5. **Servicio.** En los tres cortes medidos el 2026-12-03, `/salud` de A respondió 200 cuando la métrica ya era 71. Durante la ventana de ping se perdieron paquetes (28 %, 84 % y 44 %) porque el sondeo siguió mientras el enlace estaba en pérdida total. Grafana, a 15 s, separa las filas: las sucursales pueden seguir en Disponible mientras BFD pasa a Caído y el camino a Respaldo.

Sin BFD, el mismo corte tardó 31191 ms, ya con la adyacencia Full antes de aplicar la pérdida. Un intento de 304 ms no vale: quitar `use-bfd` tira la adyacencia y la ruta ya estaba en el respaldo antes del `netem`.

Los enlaces sin BFD (PE1–P2 y P1–PE2) esperan el dead interval de OSPF, unos 40 s, y además no están en el camino principal: cortarlos no mueve la métrica 31.

`netem` deja la interfaz arriba. Apagarla con un comando de RouterOS no reproduce una avería del medio, y en las PC el `arranque.sh` heredado de FRR volvería a subir una interfaz de datos. Por eso los casos usan pérdida del 100 %. [netem en Containerlab](https://containerlab.dev/cmd/tools/netem/set/)

## 6. Glosario de consulta

| Término | Qué hace en esta red |
| --- | --- |
| CE / PE / P | CE es el router de la sede, PE el borde del operador, P el tránsito. Aquí los ocho son CHR |
| `CUST` / `CUST_B` | VRF de la empresa A y de la empresa B. Nombres elegidos, no protocolos |
| ether / eth | `ether` es el puerto dentro de RouterOS. `eth` es la veth del contenedor. `ethN` = `ether(N+1)` |
| CHR | Cloud Hosted Router. Imagen `mikrotik/chr:7.24.5`, arrancada por Containerlab con QEMU. En esta VM no hay KVM anidado, así que usa TCG |
| Licencia free | Nivel que activa el CHR sin archivo de licencia. Limita cada interfaz a 1 Mbit/s de subida |
| Loopback | `10.255.255.1` PE1, `.2` P1, `.3` PE2, `.4` P2. Identidad, transporte LDP y salto BGP |
| OSPF / métrica 31 | Camino de menor costo. 10+10+10 de los enlaces más 1 de la loopback. En FRR la misma suma de enlaces se ve como 30 |
| Métrica 71 / 101 | Respaldo PE1 → P2 → PE2, y el otro camino PE1 → P1 → PE2. 101 sigue saliendo por ether3 |
| BFD | Detección rápida. Aquí 200 ms × 5 en los tres enlaces de costo 10 |
| LDP / FEC / LSP | LDP anuncia la etiqueta de cada loopback. El camino etiquetado es de ida; la vuelta tiene otra pila |
| Push / swap / pop / PHP | Añadir, sustituir o retirar una etiqueta. PHP es el pop que hace el penúltimo salto |
| implicit-null | Etiqueta reservada 3. No viaja. P2, al verla en la FIB, entrega solo la VPN |
| S / TTL / TC | Fondo de pila, límite de saltos y clase de tráfico de una entrada MPLS |
| VRF / RD / RT | Tabla por cliente, distinguisher que hace único el prefijo en VPNv4, y target que decide la importación |
| VPNv4 | Familia BGP que lleva prefijo, RD, RT y etiqueta de servicio entre los PE |
| eBGP | Sesión entre el PE (AS 65000) y el CE (65101, 65102, 65201 o 65202) |
| RIB / FIB | Rutas aprendidas, incluidas las filtradas, y rutas instaladas para reenviar. Un prefijo `filtered` puede verse en el RIB y no en `/ip/route` |
| LFIB | Qué hacer con cada etiqueta entrante. En CHR, `/mpls/forwarding-table` |
| veth / netem | Cable virtual de Containerlab, y el emulador de pérdida que usa `tc` para cortar sin apagar la interfaz |
| Inferido | Tramo del camino que no está en la FIB de PE1 y se deduce del siguiente salto más la topología |
| Sin medición / Sin datos | La interfaz no tiene contador, o la serie tiene más de 50 s. No es lo mismo que `caído` |
| Tiempo nativo | Reloj del protocolo en el router. LDP en esta versión no lo entrega: la celda dice `Sin dato` |
| Observado al menos desde | Reloj del colector. Cota inferior mientras el estado no cambie. Un reinicio del colector lo pone a cero |
| Idempotency-Key | Cabecera HTTP. La misma clave devuelve el mismo folio |
| Prometheus / Grafana | Series cada 15 s, retención 6 h, tablero en `127.0.0.1:3001` |
| Flow Panel | Panel 1.20.1 que pinta el SVG del núcleo y enlaza cada celda con el detalle |

**RD, RT y etiqueta.** El RD da a la ruta un nombre único dentro de VPNv4. El RT decide en qué VRF importarla. Cuando el paquete llega por el núcleo, la etiqueta VPN le dice al PE en qué tabla buscar. Son tres decisiones distintas.

## 7. Lectura de los archivos

### 7.1 mpls-nos.clab.yml

| Bloque | Qué representa |
| --- | --- |
| `name: mpls-nos` | Laboratorio. Los contenedores se llaman `clab-mpls-nos-<nodo>` |
| `mgmt` | Red `mpls-nos-mgmt`, `172.20.22.0/24`. No es la del laboratorio FRR |
| `kinds.mikrotik_chr` | Imagen `mikrotik/chr:7.24.5`, 512 MiB y 1 vCPU por router, espera de arranque 900 s |
| `nodes.pe1`, `pe2`, `p`, `p2`, `ce*` | Cada uno con `mgmt-ipv4` fija y `startup-config: configs/<nodo>.rsc` |
| `nodes.pc-*`, `srv-*` | Reutilizan `../MPLS-EMPRESARIAL/apps/pedidos` y `arranque.sh`. La variable `EMPRESA` distingue los servidores |
| `links` | Trece cables. El extremo CHR se escribe `etherN`. `mtu: 1600` en la veth |

### 7.2 configs/*.rsc

Un archivo por router. RouterOS lo importa al arrancar. Si la importación falla, el resto del archivo no se aplica: el log lo dice con `startup config import FAILED`.

| Bloque | Qué hace |
| --- | --- |
| Direcciones e interfaces | Loopback, `/31` de núcleo o de acceso, y la LAN en los CE |
| OSPF | Plantillas por interfaz, costo, área 0 y `use-bfd=yes` solo en los tres enlaces de costo 10 |
| LDP | Transporte en la loopback e interfaces de núcleo |
| MPLS | Reenvío de etiquetas. La distribución la hace LDP |
| BGP y VRF, solo en los PE | `CUST` y `CUST_B`, RD, RT, sesión VPNv4 con el otro PE y eBGP con cada CE |
| Filtros | Cadenas que aceptan el prefijo contratado y rechazan el resto. CP-09 inserta una aceptación temporal delante del rechazo y la retira |
| BGP, solo en los CE | AS de la sede, red anunciada y filtro hacia el PE |

P1 y P2 no tienen BGP ni VRF. Sus archivos se quedan en OSPF, LDP y las direcciones del núcleo.

### 7.3 Scripts

| Archivo | Qué hace |
| --- | --- |
| `scripts/ensayo-bfd.py` | Corta P1–P2 con `netem`, mide hasta ver métrica 71 y restaura. Después quita `use-bfd`, espera la adyacencia Full y mide una vez sin BFD. Al salir repone `use-bfd=yes` y retira la pérdida |
| `scripts/prefijo-no-autorizado.py` | Hace que CE1 anuncie `10.99.99.0/24`, comprueba que PE1 lo filtra y retira la regla y el blackhole |
| `arranque.sh` de MPLS-EMPRESARIAL | Solo en las PC y los servidores. No corre dentro de los CHR |

### 7.4 Aplicación de pedidos

Vive en `../MPLS-EMPRESARIAL/apps/pedidos` y se monta en `/opt/pedidos`. `server.py` escucha en el puerto 8080, identifica la empresa con `EMPRESA` y guarda los pedidos en `/tmp`. `cliente.py` abre el socket desde `10.10.10.10`. Subcomandos: `salud`, `sonda`, `alta` y `consultar`.

### 7.5 Anotaciones de TopoViewer

`mpls-nos.clab.yml.annotations.json` coloca los nodos y los grupos. No cambia direcciones ni protocolos. TopoViewer muestra la veth, no el `ether`.

## 8. Observabilidad: cómo se construye cada cifra

```mermaid
flowchart LR
  ROS["REST en los cuatro routers del núcleo"] --> COL["colector.py cada 15 s"]
  VETH["una veth por enlace del núcleo"] --> COL
  S["salud en pc-a y pc-b"] --> COL
  COL --> PR["Prometheus, 6 h"]
  PR --> G["Grafana en :3001"]
```

| Pieza | Papel |
| --- | --- |
| `colector/colector.py` | Lee OSPF, LDP, BFD, BGP, la FIB y la ruta de PE1. Publica `l3vpn_*`. No modifica el router |
| `colector/pruebas.py` | Clasifica principal, respaldo, otro camino e inferido sin encender el laboratorio |
| `grafana/mapa_flujo.py` | Dibuja el núcleo a partir de los cinco enlaces reales y enlaza cada celda |
| `grafana/construir_dashboard.py` | Escribe los tres JSON. Grafana no ejecuta este script |
| `compose.yml` | Grafana 11.6.3 en `127.0.0.1:3001`, Prometheus y el colector. Instala el Flow Panel 1.20.1 si falta |

El colector muestrea cada 15 s. Una muestra con más de 50 s se muestra como `Sin datos`. El caudal de una interfaz que no se mide es `Sin medición`. RX y TX no se suman entre los dos extremos del mismo cable.

La cuenta de protocolos sale del inventario, no de cuántos vecinos respondan en ese instante: 10 vistas OSPF, 10 vistas LDP, 6 vistas BFD, 1 sesión VPNv4 leída en PE1 y 4 sesiones eBGP leídas en el PE. Una fila OSPF, LDP o BFD es la vista de un extremo. Si el vecino deja de aparecer en una consulta completa, la fila dice «Vecino ausente» y el denominador no baja.

El camino principal marca PE1—P1 como instalado y P1—P2 más P2—PE2 como inferidos. El respaldo marca PE1—P2 como instalado y P2—PE2 como inferido. La métrica 101 por ether3 marca PE1—P1 como instalado y P1—PE2 como inferido.

El detalle de los clics, de los colores y de las dos trampas del Flow Panel está en [observabilidad/README.md](observabilidad/README.md).

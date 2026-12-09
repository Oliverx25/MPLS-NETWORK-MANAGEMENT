# L3VPN en CHR · Guía de ejecución y pruebas

Esta guía lleva el laboratorio `mpls-nos` desde el despliegue hasta la evidencia. Cada caso dice qué terminal abrir, qué ejecutar, qué tiene que responder y, cuando la prueba es de plano de datos, qué filtro poner en Wireshark.

La prueba completa se considera superada cuando:

- Las dos aplicaciones responden con su propia identidad en `http://10.20.20.10:8080`.
- El prefijo exclusivo de B (`10.202.20.10/32`) no existe en la VRF de A.
- PE1 pasa de métrica 31 a 71 al cortar P1–P2 y vuelve a 31 al restaurarlo, sin que ninguna empresa pierda el servicio de forma permanente.

**Dónde ejecutar los comandos.** Todo corre en Bash dentro de la VM, en `/home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS`, salvo las consolas SSH de CHR y las capturas, que tienen su propia terminal. El laboratorio FRR puede seguir encendido: usa otra red de gestión y otro Grafana.

**Contenido**

1. [Qué despliega el proyecto](#1-qué-despliega-el-proyecto)
2. [Terminales y herramientas](#2-terminales-y-herramientas)
3. [Desplegar el laboratorio y el tablero](#3-desplegar-el-laboratorio-y-el-tablero)
4. [Cómo leer Grafana durante las pruebas](#4-cómo-leer-grafana-durante-las-pruebas)
5. [Casos de prueba](#5-casos-de-prueba)
6. [Guion de demostración](#6-guion-de-demostración)
7. [Diagnóstico](#7-diagnóstico)
8. [Resultados medidos](#8-resultados-medidos)

## 1. Qué despliega el proyecto

Doce contenedores. Ocho son CHR (`mikrotik/chr:7.24.5`, kind `mikrotik_chr`) y cuatro son terminales Python. El contenedor se llama `clab-mpls-nos-<nodo>`. La gestión es fija:

| Nodo | Gestión | Consola |
| --- | --- | --- |
| pe1, p, pe2, p2 | 172.20.22.11–14 | `ssh admin@172.20.22.1x` |
| ce1, ce2, ce-b1, ce-b2 | 172.20.22.21–24 | `ssh admin@172.20.22.2x` |
| pc-a, pc-b, srv-a, srv-b | 172.20.22.31–34 | `docker exec -it clab-mpls-nos-<nodo> sh` |

La contraseña de CHR es `admin`. `ether1` es la gestión. La veth `ethN` del contenedor es `ether(N+1)` dentro de RouterOS. La tabla completa de cables está en el [README](README.md#núcleo).

RouterOS suma el costo 1 de la loopback. Hacia `10.255.255.3/32`, PE1 instala 31 por `10.0.12.1%ether3` cuando el camino es PE1 → P1 → P2 → PE2. El respaldo es 71 por `10.0.14.1%ether4`. El otro camino, PE1 → P1 → PE2, es 101 y sigue saliendo por ether3.

BFD solo está en los tres enlaces de costo 10. En 7.24.5 la sesión P1–P2 negocia 200 ms, 200 ms y multiplicador 5 (hold de 1 s). No se puede copiar el temporizador 300 ms × 3 de FRR: el objeto de configuración solo admite interfaces.

La licencia gratuita limita cada interfaz a 1 Mbit/s. Los pedidos y los ping de estas pruebas caben. No uses esta variante para comparar caudal con FRR.

## 2. Terminales y herramientas

Abre estas terminales en la VM y déjalas abiertas durante la sesión. El número es el que citan los casos.

| Terminal | Dónde | Para qué |
| --- | --- | --- |
| T1 | Bash en `MPLS-EMPRESARIAL-NOS` | Despliegue, `netem`, scripts, consultas REST y clientes HTTP |
| T2 | `ssh admin@172.20.22.11` | Consola de PE1 |
| T3 | `ssh admin@172.20.22.12` | Consola de P1 |
| T4 | `ssh admin@172.20.22.14` | Consola de P2 |
| T5 | `ssh admin@172.20.22.13` | Consola de PE2 |
| T6, T7, T8 | Una por `dumpcap` | Captura de PE1, P1 y P2. Solo en CP-10 |
| Navegador | <http://127.0.0.1:3001> | Grafana. Menú lateral cerrado, zona `America/Mexico_City` |

Si entras a la VM por SSH desde tu portátil y Grafana no abre en el navegador local, reenvía el puerto:

```bash
ssh -L 3001:127.0.0.1:3001 oliverx25@<ip-de-la-vm>
```

En T1 deja preparada la consulta REST. No imprime la contraseña en el historial de los routers:

```bash
cd /home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS
ros() { curl -fsS -u admin:admin "http://$1$2"; }
```

Ejemplo, la ruta de PE1 hacia la loopback de PE2:

```bash
ros 172.20.22.11 /rest/routing/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("dst-address")=="10.255.255.3/32" and f.get("routing-table")=="main" and f.get("active")=="true":
        print(f.get("gateway"), "metrica", f.get("ospf.metric"))
'
```

En la consola SSH el mismo dato es:

```text
/routing/route/print where dst-address=10.255.255.3/32
```

`netem` actúa sobre la veth, no sobre el nombre `ether`. El corte P1–P2 es `-n p -i eth3` y `-n p2 -i eth1`. Esos extremos son ether4 de P1 y ether2 de P2. Aplica siempre la pérdida en los dos extremos y retírala en los dos, aunque la comprobación falle. Un solo corte a la vez. Antes del siguiente, la métrica de PE1 tiene que haber vuelto a 31.

Containerlab puede imprimir `extractXStats(): unsupported kind: netem`. La pérdida se aplica igual. Para verla: `docker exec clab-mpls-nos-p tc qdisc show dev eth3`.

## 3. Desplegar el laboratorio y el tablero

### 3.1 La L3VPN

En T1:

```bash
cd /home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS
containerlab deploy -t mpls-nos.clab.yml
containerlab inspect -t mpls-nos.clab.yml
```

Containerlab vuelve antes de que CHR importe el `.rsc`. En otra lectura de T1, espera la frase en los ocho routers. Sustituye el nombre si quieres mirar otro:

```bash
docker logs -f clab-mpls-nos-pe1
```

Corta el seguimiento con Ctrl+C cuando aparezca `RouterOS ready`. Si aparece `startup config import FAILED`, el resto del archivo no se aplicó: corrige el `.rsc` y recrea solo esta topología.

```bash
containerlab destroy -t mpls-nos.clab.yml --cleanup
containerlab deploy -t mpls-nos.clab.yml
```

Ese `destroy` no toca `mpls-empresa`.

TopoViewer abre `mpls-nos.clab.yml` con [mpls-nos.clab.yml.annotations.json](mpls-nos.clab.yml.annotations.json). Muestra la veth (`ethN`). Al explicar una captura, cita el `ether` de la tabla del README.

### 3.2 Grafana

En T1, sin reiniciar los nodos:

```bash
docker compose -f observabilidad/compose.yml up -d
docker compose -f observabilidad/compose.yml ps
curl -fsS http://127.0.0.1:3001/api/health
```

Abre <http://127.0.0.1:3001>. La página de inicio es «Operación de la L3VPN empresarial», últimos 15 minutos, refresco 15 s. Cierra el menú lateral.

Después de editar el generador del tablero:

```bash
python3 observabilidad/grafana/construir_dashboard.py
python3 observabilidad/colector/pruebas.py
docker restart mpls-nos-observabilidad-colector-1   # solo si cambió colector.py
```

Grafana relee los JSON en unos 30 s. Recarga el navegador.

## 4. Cómo leer Grafana durante las pruebas

El detalle de cada serie está en [observabilidad/README.md](observabilidad/README.md). Durante una prueba, quédate en Operación con un intervalo que cubra el corte. Si vas a enseñar «volver», fija la ventana (el reloj de Grafana, no «últimos 15 minutos»): así el regreso cae en el mismo incidente.

| Qué miras | Sano | Durante el corte P1–P2 |
| --- | --- | --- |
| Sucursal A y B | `Disponible` | Siguen `Disponible` si el HTTP no se perdió. `Sin respuesta` es una sonda que sí corrió y no obtuvo 200 |
| Camino | `Principal` | `Respaldo` cuando PE1 instala métrica 71 |
| OSPF y LDP | `10 / 10` | `8 / 10` cuando faltan las dos vistas del enlace cortado |
| VPNv4 y eBGP | `1 / 1` y `4 / 4` | Siguen completos: las loopbacks se alcanzan por el otro camino |
| Mapa, trazo | PE1—P1 azul; P1—P2 y P2—PE2 azul claro; los otros dos grises | PE1—P2 morado; P2—PE2 morado claro; P1—P2 con texto `caído` |
| Mapa, texto | `disponible` en los cinco | `caído` solo en el enlace cuyo OSPF ya no está Full |
| Cronología | Cuatro filas sanas | A y B siguen en Disponible; BFD pasa a Caído; el camino pasa de Principal a Respaldo |
| Relojes | `hace unos segundos` | En una ventana histórica dicen la edad de la última muestra de ese intervalo |

El trazo claro significa tramo inferido. PE1 no publica P1—P2 ni P2—PE2: se deducen del siguiente salto `10.0.12.1` y de la topología. La palabra `disponible` o `caído` es independiente del trazo.

La cronología no tiene precisión de milisegundos. El refresco es de 15 s y la anotación marca la primera muestra que vio el cambio. La cifra en milisegundos sale de `scripts/ensayo-bfd.py`, no del gráfico.

Un clic conserva `from`, `to` y `America/Mexico_City`. Sucursal A abre la sonda, la latencia, la duración y la ruta de `CUST · empresa A`, y al volver se conserva la empresa. OSPF abre las diez vistas. El router del mapa abre las sesiones de ese equipo. Un enlace abre sus dos interfaces y el RX/TX del extremo medido.

Fuera de la retención de 6 h, las tarjetas y el mapa dicen `Sin datos` y el trazo queda gris. La cronología, al no tener ninguna muestra que colocar, muestra el aviso de Grafana «Data does not have a time field».

## 5. Casos de prueba

Ejecuta en orden. Un pedido con la VRF todavía vacía no dice nada de la aplicación. Deja el navegador en Operación.

| Caso | Qué demuestra | Toca el laboratorio |
| --- | --- | --- |
| [CP-01](#cp-01-despliegue-y-arranque) | Doce nodos y CHR listo | No |
| [CP-02](#cp-02-ospf-elige-el-camino-de-métrica-31) | OSPF y la métrica 31 | No |
| [CP-03](#cp-03-ldp-y-la-tabla-de-reenvío) | LDP, swap y PHP en la FIB | No |
| [CP-04](#cp-04-cada-vrf-solo-ve-a-su-empresa) | Rutas separadas y VPNv4 | No |
| [CP-05](#cp-05-ebgp-de-acceso) | Cuatro sesiones con prefijos filtrados | No |
| [CP-06](#cp-06-la-pc-de-a-llega-a-su-servidor) | Camino de datos con la aplicación | No |
| [CP-07](#cp-07-dos-empresas-la-misma-url) | Identidad, aislamiento e idempotencia | Crea pedidos |
| [CP-08](#cp-08-el-prefijo-exclusivo-de-b-no-entra-en-a) | A no tiene ruta al `/32` de B | No |
| [CP-09](#cp-09-el-pe-rechaza-un-prefijo-no-contratado) | El filtro de PE1 descarta `10.99.99.0/24` | Temporal, el script lo retira |
| [CP-10](#cp-10-la-pila-de-etiquetas-en-wireshark) | Push, swap y PHP en la captura | No |
| [CP-11](#cp-11-corte-del-enlace-p1p2) | Respaldo de métrica 71 y servicio vivo | Temporal, `netem` |
| [CP-12](#cp-12-los-otros-cuatro-cortes) | El resto de enlaces del núcleo | Temporal, `netem` |
| [CP-13](#cp-13-pérdida-de-telemetría) | `Sin datos` no es una caída | Para el colector |
| [CP-14](#cp-14-ensayo-de-bfd) | Detección con BFD y sin BFD | Temporal, el script restaura |
| [CP-15](#cp-15-recursos-de-la-vm) | Consumo de la VM | No |
| [CP-16](#cp-16-recuperación-tras-reiniciar-un-nodo) | Un CE vuelve a importar | Reinicia un contenedor |

### CP-01. Despliegue y arranque

**Objetivo.** Confirmar que los doce nodos están arriba y que los ocho CHR terminaron de importar.

**Terminales.** T1.

**Pasos.**

1. Despliega, si aún no lo hiciste, con la sección 3.
2. Lista los nodos:

   ```bash
   containerlab inspect -t mpls-nos.clab.yml
   docker ps --filter name=clab-mpls-nos- --format '{{.Names}} {{.Status}}'
   ```

3. Confirma el arranque de un router y de un servidor:

   ```bash
   docker logs clab-mpls-nos-pe1 2>&1 | grep -E 'RouterOS ready|import FAILED' | tail -5
   docker logs clab-mpls-nos-srv-a 2>&1 | grep arranque | tail -5
   ```

**Resultado esperado.** Doce contenedores en marcha. PE1 muestra `RouterOS ready` y no `import FAILED`. `srv-a` termina en `arranque: srv-a listo`.

**En Grafana.** Unos minutos después del arranque (OSPF, LDP y BGP tienen que converger, y CHR en TCG tarda más que FRR), Operación muestra las dos sucursales en `Disponible`, el camino en `Principal` y `10 / 10`, `10 / 10`, `1 / 1`, `4 / 4`. A la izquierda de la cronología puede haber un tramo sin muestras: es el arranque.

**Wireshark.** No hace falta.

### CP-02. OSPF elige el camino de métrica 31

**Objetivo.** Ver las diez vistas OSPF y que PE1 llega a PE2 por P1.

**Terminales.** T1 para REST. T2 y T3 si quieres la misma salida en la consola.

**Pasos.** En T1:

```bash
ros 172.20.22.12 /rest/routing/ospf/neighbor | python3 -m json.tool
ros 172.20.22.14 /rest/routing/ospf/neighbor | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    print(f.get("router-id"), f.get("interface"), f.get("state"))
'
ros 172.20.22.11 /rest/routing/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("dst-address")=="10.255.255.3/32" and f.get("routing-table")=="main" and f.get("active")=="true":
        print(f.get("gateway"), f.get("ospf.metric"))
'
docker exec clab-mpls-nos-pe1 ping -c 4 10.255.255.3
```

El ping sale del CHR por la tabla principal. Si el contenedor no resuelve el comando, usa T2:

```text
/ping 10.255.255.3 count=4
/routing/ospf/neighbor/print
```

En T3:

```text
/routing/ospf/neighbor/print
/routing/route/print where dst-address=10.255.255.3/32
```

**Resultado esperado.**

- P1 tiene tres vecinos `Full`: PE1 `10.255.255.1` por ether2, PE2 `10.255.255.3` por ether3 y P2 `10.255.255.4` por ether4.
- P2 ve a `.1`, `.2` y `.3`.
- PE1 instala `10.255.255.3/32` activo, métrica 31, gateway `10.0.12.1%ether3`.
- El ping devuelve 4 de 4.
- En P1, la salida hacia PE2 es `10.0.24.1%ether4`, no el enlace directo de costo 90.

**En Grafana.** OSPF `10 / 10`. Camino `Principal`. En el mapa, PE1—P1 azul y `disponible`; P1—P2 y P2—PE2 azul claro y `disponible`. Un clic en OSPF abre las diez filas en `Full`.

**Wireshark.** No hace falta. Si quieres ver los Hello, captura `pe1 eth2` con filtro de visualización `ospf`.

### CP-03. LDP y la tabla de reenvío

**Objetivo.** Ver las diez vistas LDP y, en la FIB, el push de PE1, el swap de P1 y el PHP de P2.

**Terminales.** T1. T2, T3 y T4 para la consola.

**Pasos.** En T1:

```bash
for ip in 11 12 13 14; do
  echo "--- 172.20.22.$ip"
  ros 172.20.22.$ip /rest/mpls/ldp/neighbor | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    print(f.get("transport-address") or f.get("lsr-id") or f.get("addresses"), f.get("state") or f.get("operational") or f.get("running"))
'
done
ros 172.20.22.11 /rest/mpls/forwarding-table | python3 -m json.tool
ros 172.20.22.12 /rest/mpls/forwarding-table | python3 -m json.tool
ros 172.20.22.14 /rest/mpls/forwarding-table | python3 -m json.tool
```

En T2, T3 y T4:

```text
/mpls/ldp/neighbor/print
/mpls/forwarding-table/print
```

**Resultado esperado.**

- P1 y P2 tienen tres vecinos operativos. PE1 tiene dos, hacia `10.255.255.2` y `10.255.255.4`. La dirección de transporte es la loopback.
- En PE1, el FEC `10.255.255.3` sale con etiqueta de transporte (en la corrida del 2026-12-03 era 19) por `10.0.12.1`.
- En P1, esa etiqueta de entrada cambia por otra de salida (en esa corrida, 19 por 20) hacia `10.0.24.1`. Es el swap.
- En P2, la entrada hacia PE2 sale como `impl-null`. Es el PHP: en el cable solo viaja la etiqueta VPN.
- RouterOS no entrega el uptime nativo de LDP. En el detalle, «Tiempo nativo» dice `Sin dato`. «Observado al menos desde» es el reloj del colector.

Los números de etiqueta cambian entre despliegues. El tablero los lee de la FIB en cada muestra.

**En Grafana.** LDP `10 / 10`. En Detalle, Protocolo = LDP, diez filas `OPERATIONAL`.

**Wireshark.** La comprobación en el cable es CP-10. Aquí basta la FIB.

### CP-04. Cada VRF solo ve a su empresa

**Objetivo.** Comprobar que `CUST` y `CUST_B` tienen las mismas LAN con distinta etiqueta VPN, y que P1 no conoce esas LAN.

**Terminales.** T1. T2 para PE1 y T3 para P1.

**Pasos.** En T1:

```bash
ros 172.20.22.11 /rest/ip/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    tabla = f.get("routing-table")
    dst = f.get("dst-address")
    if tabla in ("CUST", "CUST_B") and dst in ("10.10.10.0/24", "10.20.20.0/24", "10.202.20.10/32"):
        print(tabla, dst, f.get("gateway"), f.get("immediate-gw"))
'
ros 172.20.22.11 /rest/routing/bgp/session | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if "vpn" in str(f.get("name","")).lower() or f.get("remote.address") in ("10.255.255.3", "10.255.255.3/32"):
        print(f.get("name"), f.get("remote.address"), f.get("established"))
'
ros 172.20.22.12 /rest/ip/route | python3 -c '
import json,sys
vistos = [f.get("dst-address") for f in json.load(sys.stdin)]
for p in ("10.10.10.0/24", "10.20.20.0/24", "10.202.20.10/32"):
    print(p, "PRESENTE" if p in vistos else "ausente")
'
```

En T2:

```text
/ip/route/print where routing-table=CUST
/ip/route/print where routing-table=CUST_B
/routing/bgp/session/print
```

En T3:

```text
/ip/route/print where dst-address=10.10.10.0/24
/ip/route/print where dst-address=10.20.20.0/24
```

**Resultado esperado.**

| Tabla en PE1 | Tiene que aparecer | No tiene que aparecer |
| --- | --- | --- |
| `CUST` | `10.10.10.0/24` por el CE de A; `10.20.20.0/24` hacia `10.255.255.3` con transporte y VPN de A | `10.202.20.10/32` |
| `CUST_B` | `10.10.10.0/24` por el CE de B; `10.20.20.0/24` y `10.202.20.10/32` hacia `10.255.255.3`, con otra etiqueta VPN | la LAN de A como si fuera de B |

En la corrida del 2026-12-03 la etiqueta de transporte era 19 en las dos VRF. La VPN era 16 en `CUST` y 17 en `CUST_B`. P1 no lista `10.10.10.0/24`, `10.20.20.0/24` ni `10.202.20.10/32`. La sesión VPNv4 con `10.255.255.3` está establecida.

**En Grafana.** VPNv4 `1 / 1`. Un clic en Sucursal A abre la sonda de `CUST · empresa A` y, en la misma página, la ruta `10.20.20.0/24`: estado `instalada`, salto BGP `10.255.255.3`, siguiente salto `10.0.12.1`, interfaz ether3. Sucursal B abre la otra empresa, con la misma transporte y otra VPN.

**Wireshark.** No hace falta.

### CP-05. eBGP de acceso

**Objetivo.** Confirmar las cuatro sesiones PE–CE y que cada CE solo entrega lo contratado.

**Terminales.** T1. Si quieres la consola del CE de A, `ssh admin@172.20.22.21`.

**Pasos.**

```bash
ros 172.20.22.11 /rest/routing/bgp/session | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    print(f.get("name"), f.get("remote.address"), f.get("remote.as"), f.get("established"), f.get("prefix-count"))
'
ros 172.20.22.13 /rest/routing/bgp/session | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    print(f.get("name"), f.get("remote.address"), f.get("remote.as"), f.get("established"), f.get("prefix-count"))
'
```

**Resultado esperado.** Cuatro sesiones de acceso establecidas, además de la VPNv4 entre PE:

| Sesión | AS remoto | Qué anuncia el CE |
| --- | --- | --- |
| PE1 hacia `192.168.1.1` | 65101 | `10.10.10.0/24` |
| PE1 hacia `192.168.11.1` | 65201 | `10.10.10.0/24` |
| PE2 hacia `192.168.2.1` | 65102 | `10.20.20.0/24` |
| PE2 hacia `192.168.12.1` | 65202 | `10.20.20.0/24` y `10.202.20.10/32` |

Los `/31` de acceso no se exportan.

**En Grafana.** eBGP `4 / 4`. En Detalle, Protocolo = eBGP, cuatro filas `Established`. Cada fila es una sesión leída en el PE, no una vista en el CE.

**Wireshark.** Para ver el UPDATE, captura el acceso `pe1 eth1` (ether2 hacia CE1) con filtro de visualización `tcp.port == 179`. No es necesario para dar el caso por bueno.

### CP-06. La PC de A llega a su servidor

**Objetivo.** Recorrer el camino de datos con la aplicación.

**Terminales.** T1.

**Pasos.**

```bash
docker exec clab-mpls-nos-pc-a ip route get 10.20.20.10
docker exec clab-mpls-nos-srv-a head -n 1 /tmp/pedidos.log
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
```

**Resultado esperado.** `10.20.20.10 via 10.10.10.1 dev eth1 src 10.10.10.10`. El log del servidor empieza con `escuchando 0.0.0.0:8080 empresa=A`. A imprime `200` y `{"empresa": "A", "estado": "ok"}`. B imprime `200` y `"empresa": "B"`.

**En Grafana.** Las dos sucursales en `Disponible`. Los relojes de Sondas dicen `hace unos segundos`. La latencia está en el detalle, no repetida en la portada.

**Wireshark.** Opcional. Si ya tienes CP-10 montado, este `salud` es el tráfico que vas a seguir.

### CP-07. Dos empresas, la misma URL

**Objetivo.** Registrar un pedido desde cada sucursal en la misma URL y comprobar identidad, aislamiento e idempotencia.

**Terminales.** T1.

**Pasos.** Cambia `001` si ya usaste esa clave.

```bash
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py alta \
  --clave demo-A-001 --articulo "cable de red" --cantidad 2
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py alta \
  --clave demo-A-001 --articulo "cable de red" --cantidad 2
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py alta \
  --clave demo-B-001 --articulo "cable de red" --cantidad 2
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py consultar A-0001
docker exec clab-mpls-nos-srv-a tail -n 5 /tmp/pedidos.log
docker exec clab-mpls-nos-srv-b tail -n 5 /tmp/pedidos.log
```

**Resultado esperado.**

| Llamada | Resultado |
| --- | --- |
| Primera alta de A | HTTP `201`, `"empresa": "A"`, folio `A-0001` si es el primero |
| Misma clave | HTTP `200` y el mismo folio |
| Alta de B | HTTP `201`, `"empresa": "B"`, otro folio |
| B consulta el folio de A | HTTP `404`, `"empresa": "B"`, `"error": "folio desconocido"` |

Los dos logs muestran `origen=10.10.10.10`. El de A no contiene el POST de B.

**En Grafana.** No hay un panel de pedidos. Las sucursales siguen en `Disponible`. En el detalle, el caudal de PE1—P1 (RX y TX por separado, medido en PE1 eth2) se mueve un poco durante las altas.

**Wireshark.** Si capturas a la vez, el filtro de visualización del pedido es el de CP-10. Sigue el flujo TCP en un enlace de acceso (`pe1 eth1` o `pe2 eth2`) con `tcp.port == 8080` y Follow TCP Stream. Ahí se lee el JSON. En el núcleo el mismo filtro sigue el segmento, y `mpls` muestra las etiquetas.

### CP-08. El prefijo exclusivo de B no entra en A

**Objetivo.** A intenta llegar a `10.202.20.10` y PE1 no tiene ruta en `CUST`. B sí llega a su servidor.

**Terminales.** T1. T2 para confirmar la VRF.

**Pasos.**

```bash
docker exec -e DESTINO=10.202.20.10 -e TIMEOUT=3 clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py sonda
docker exec -e DESTINO=10.202.20.10 -e TIMEOUT=3 clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py sonda
ros 172.20.22.11 /rest/ip/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("dst-address")=="10.202.20.10/32":
        print(f.get("routing-table"), f.get("gateway"))
'
```

En T2:

```text
/ip/route/print where dst-address=10.202.20.10/32
```

**Resultado esperado.** La sonda de A termina sin HTTP 200. En la corrida del 2026-12-03 fue `Errno 101`, ICMP *net unreachable* desde `192.168.1.0` (PE1). La sonda de B imprime `200` y `"empresa": "B"`. El `/32` aparece en `CUST_B` y no en `CUST`.

**En Grafana.** No cambia. La sonda del colector va a `10.20.20.10`, no al `/32`. Las dos sucursales siguen en `Disponible`: el fallo de A es una ruta que no está en su VRF.

**Wireshark.** En `pe1 eth1` (acceso de A, sin MPLS), filtro de visualización:

```text
ip.src == 10.10.10.10 && ip.dst == 10.202.20.10
```

Se ve el intento. No aparece una respuesta del servidor de B. En `pe1 eth4` (veth hacia CE-B1, ether5) el mismo filtro durante la sonda de B sí continúa hacia el núcleo.

### CP-09. El PE rechaza un prefijo no contratado

**Objetivo.** CE1 ofrece `10.99.99.0/24` y PE1 lo deja en el RIB como filtrado. No entra en la FIB de `CUST`.

**Terminales.** T1. El script habla REST con CE1 (`172.20.22.21`) y PE1 (`172.20.22.11`) y retira la regla y la ruta aunque la comprobación falle.

**Pasos.**

```bash
python3 scripts/prefijo-no-autorizado.py
```

**Resultado esperado.** El script imprime que el prefijo está filtrado (`filtered=true`) y que no aparece en `/ip/route`. Al terminar, la regla de prueba y el blackhole ya no están. Si el script sale con error, vuelve a leer las reglas de CE1 antes de seguir:

```bash
ros 172.20.22.21 /rest/routing/filter/rule | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("chain")=="hacia-pe":
        print(f.get(".id"), f.get("rule"))
'
```

Solo debe quedar el rechazo que ya venía en `configs/ce1.rsc`, no la línea `accept` de `10.99.99.0/24`.

**En Grafana.** eBGP sigue en `4 / 4`. El prefijo rechazado no cuenta como sesión caída.

**Wireshark.** No hace falta.

### CP-10. La pila de etiquetas en Wireshark

**Objetivo.** Ver, sobre el mismo segmento TCP, el push de PE1, el swap de P1 y el PHP de P2.

**Por qué estas interfaces.** El pedido de A entra a PE1 por ether2 (veth `eth1`, sin MPLS), sale hacia P1 por ether3 (veth `eth2`), P1 lo reenvía hacia P2 por ether4 (veth `eth3`) y P2 lo entrega a PE2 por ether3 (veth `eth2`). La veth vive en el netns del CHR. En este anfitrión `tcpdump` no abre esa interfaz desde fuera. La captura que funcionó une `dumpcap` de `ghcr.io/srl-labs/wireshark-vnc-docker` al netns del contenedor.

**Terminales.** T6, T7 y T8 para las tres capturas. T1 para generar el pedido. Wireshark en el portátil, o `tcpdump -r` en T1, para el filtro de visualización.

**Pasos.**

1. En T1 crea el directorio y confirma que el camino es el principal. Si la métrica no es 31, no captures todavía: estarías viendo el respaldo.

   ```bash
   mkdir -p /tmp/capturas-nos
   ros 172.20.22.11 /rest/routing/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("dst-address")=="10.255.255.3/32" and f.get("active")=="true" and f.get("routing-table")=="main":
        print(f.get("gateway"), f.get("ospf.metric"))
'
   ```

2. Arranca una captura en cada terminal. `-c 80` corta sola después de 80 tramas MPLS. Sin `-c`, paras con Ctrl+C cuando T1 haya impreso el HTTP.

   T6, salida de PE1 hacia P1:

   ```bash
   docker run --rm --network container:clab-mpls-nos-pe1 \
     --cap-add NET_RAW --cap-add NET_ADMIN \
     -v /tmp/capturas-nos:/capturas \
     ghcr.io/srl-labs/wireshark-vnc-docker \
     dumpcap -i eth2 -c 80 -f 'ether proto 0x8847' -w /capturas/pe1-eth2.pcapng
   ```

   T7, salida de P1 hacia P2:

   ```bash
   docker run --rm --network container:clab-mpls-nos-p \
     --cap-add NET_RAW --cap-add NET_ADMIN \
     -v /tmp/capturas-nos:/capturas \
     ghcr.io/srl-labs/wireshark-vnc-docker \
     dumpcap -i eth3 -c 80 -f 'ether proto 0x8847' -w /capturas/p-eth3.pcapng
   ```

   T8, salida de P2 hacia PE2:

   ```bash
   docker run --rm --network container:clab-mpls-nos-p2 \
     --cap-add NET_RAW --cap-add NET_ADMIN \
     -v /tmp/capturas-nos:/capturas \
     ghcr.io/srl-labs/wireshark-vnc-docker \
     dumpcap -i eth2 -c 80 -f 'ether proto 0x8847' -w /capturas/p2-eth2.pcapng
   ```

   `ether proto 0x8847` es el filtro de captura BPF: se queda con MPLS unicast y deja fuera OSPF, BFD y la gestión `172.20.22.0/24`.

3. Cuando las tres capturas estén escuchando, en T1 genera el segmento. Usa un folio que ya exista o consulta la salud, que también es TCP/8080:

   ```bash
   docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
   ```

4. Abre los tres archivos. En Wireshark, filtro de visualización (no es el de captura):

   ```text
   mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.port == 8080
   ```

   Para ver solo el SYN de ida:

   ```text
   mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.flags.syn == 1 && tcp.flags.ack == 0
   ```

   En la columna de etiquetas, o en el detalle MPLS, anota el valor y el bit S. Comprueba el mismo número de secuencia TCP en los tres archivos: es el mismo segmento.

   Si prefieres no abrir Wireshark:

   ```bash
   tcpdump -nn -e -r /tmp/capturas-nos/pe1-eth2.pcapng 'ether proto 0x8847' | head
   tcpdump -nn -e -r /tmp/capturas-nos/p-eth3.pcapng 'ether proto 0x8847' | head
   tcpdump -nn -e -r /tmp/capturas-nos/p2-eth2.pcapng 'ether proto 0x8847' | head
   ```

**Resultado esperado.** Ida `10.10.10.10 → 10.20.20.10`, camino principal. Los números son los de la corrida del 2026-12-03; en otro despliegue cambian y tienen que coincidir con la FIB de CP-03 y con la tabla de ruta de Grafana.

| Archivo | Dónde | Qué se ve |
| --- | --- | --- |
| `pe1-eth2.pcapng` | PE1 ether3 hacia P1 | Push. Transporte (19, S=0) y VPN (16, S=1). Direcciones del enlace `10.0.12.0` / `10.0.12.1` |
| `p-eth3.pcapng` | P1 ether4 hacia P2 | Swap. La externa pasa de 19 a 20. La VPN 16 no cambia |
| `p2-eth2.pcapng` | P2 ether3 hacia PE2 | PHP. Solo queda la 16 con S=1 |

En la vuelta, P2 impone transporte y PE1 recibe solo la VPN: P1 hace PHP del retorno. Para verlo, repite la captura y filtra `ip.src == 10.20.20.10 && ip.dst == 10.10.10.10`.

El acceso, si quieres cerrar el recorrido, se captura sin el filtro MPLS porque ahí no hay etiquetas. En otra terminal:

```bash
docker run --rm --network container:clab-mpls-nos-pe1 \
  --cap-add NET_RAW --cap-add NET_ADMIN \
  -v /tmp/capturas-nos:/capturas \
  ghcr.io/srl-labs/wireshark-vnc-docker \
  dumpcap -i eth1 -c 40 -f 'tcp port 8080' -w /capturas/pe1-eth1.pcapng
```

Filtro de visualización: `ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.port == 8080`. Ethernet, IPv4 y TCP, sin MPLS.

**En Grafana.** La tabla de ruta de Sucursal A muestra la misma etiqueta de transporte y la misma VPN que `pe1-eth2.pcapng`. El caudal de ese enlace está en el detalle, medido solo en PE1 eth2, con RX y TX por separado.

### CP-11. Corte del enlace P1–P2

**Objetivo.** Cortar el enlace central, predecir el respaldo (PE1 → P2 → PE2, métrica 71) y ver que las dos empresas siguen respondiendo. Distinguir, en Grafana, el cambio de camino del impacto HTTP.

**Terminales.** T1 para el corte. T2 para la ruta. Navegador en Operación. No lances `ensayo-bfd.py` para este caso: ese script además apaga `use-bfd` y repite varias veces. Aquí el corte es solo `netem`.

**Pasos.**

1. Punto de partida. En T2:

   ```text
   /routing/route/print where dst-address=10.255.255.3/32
   ```

   Tiene que estar activa la métrica 31 por `10.0.12.1%ether3`. Anota la hora del navegador.

2. Corta los dos extremos. En T1:

   ```bash
   containerlab tools netem set -t mpls-nos.clab.yml -n p -i eth3 --loss 100
   containerlab tools netem set -t mpls-nos.clab.yml -n p2 -i eth1 --loss 100
   ```

3. Espera unos segundos (BFD declara el fallo en torno a 1 s; el tablero lo pinta en la muestra de 15 s siguiente) y comprueba:

   ```bash
   ros 172.20.22.11 /rest/routing/route | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if f.get("dst-address")=="10.255.255.3/32" and f.get("routing-table")=="main" and f.get("active")=="true":
        print(f.get("gateway"), f.get("ospf.metric"))
'
   ros 172.20.22.12 /rest/routing/bfd/session | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if str(f.get("remote-address","")).startswith("10.0.24.1"):
        print("bfd", f.get("state"))
'
   docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
   docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
   ```

4. En el navegador, fija el intervalo desde unos 30 s antes del corte hasta un instante en el que la ruta ya sea 71 y aún no hayas restaurado. Recarga.

5. Restaura, aunque el paso 3 haya fallado:

   ```bash
   containerlab tools netem reset -t mpls-nos.clab.yml -n p -i eth3
   containerlab tools netem reset -t mpls-nos.clab.yml -n p2 -i eth1
   sleep 20
   docker exec clab-mpls-nos-p tc qdisc show dev eth3
   ```

   Vuelve a leer la ruta. Tiene que regresar a 31 por `10.0.12.1%ether3`, y BFD a `up`.

**Resultado esperado.** Con la pérdida, PE1 usa `10.0.14.1%ether4`, métrica 71. BFD de P1 hacia `10.0.24.1` deja de estar `up`. Las dos consultas de salud responden `200` con su empresa. La sesión VPNv4 sigue establecida. `tc qdisc` durante el corte muestra `loss 100%`. Después del reset, `eth3` de P1 queda sin esa pérdida.

**En Grafana, con el extremo derecho del intervalo todavía dentro del corte.**

- Camino: `Respaldo`.
- Sucursal A y B: `Disponible`. El cambio de camino y el impacto HTTP son filas distintas. En la corrida del 2026-12-03 las dos sondas siguieron en Disponible mientras BFD pasaba a Caído y el camino a Respaldo.
- Mapa: PE1—P2 morado y `disponible` (salto instalado). P2—PE2 morado claro y `disponible` (inferido). P1—P2 con texto `caído`. PE1—P1 gris y `disponible` (sigue arriba y ya no está en el camino).
- OSPF y, unos 15 s después, LDP: `8 / 10`. Un clic en OSPF muestra P1 hacia P2 y P2 hacia P1 como «Vecino ausente», y las otras ocho en `Full`.
- La ruta de Sucursal A, en ese intervalo, tiene siguiente salto `10.0.14.1` e interfaz ether4.
- La anotación de la cronología cae en la primera muestra de 15 s que vio el cambio, no en el milisegundo del `netem`.

**Después de restaurar.** Camino `Principal`, BFD Establecido, protocolos `10 / 10`. Amplía el intervalo para ver el tramo Respaldo y la vuelta a Principal en la misma cronología. Un clic en Sucursal A y «Volver a Operación» regresan a ese mismo `from` y `to`.

**Wireshark.** Opcional, para ver que el SYN del respaldo ya no sale por `pe1 eth2`. Repite las capturas de CP-10 en `pe1 eth2` y `pe1 eth3` mientras el corte está puesto, genera un `salud` y filtra:

```text
mpls && ip.src == 10.10.10.10 && ip.dst == 10.20.20.10 && tcp.flags.syn == 1 && tcp.flags.ack == 0
```

El SYN aparece en `pe1 eth3` (ether4 hacia P2). En `pe1 eth2` no tiene que aparecer ese segmento.

### CP-12. Los otros cuatro cortes

**Objetivo.** Repetir el método de CP-11 en cada enlace del núcleo y comprobar que el camino coincide con la suma de costos, ya con el +1 de la loopback.

**Terminales.** T1. Navegador en Operación.

**Pasos.** Para cada fila de la tabla: `netem set` en las dos veth, lee la ruta y la salud, `netem reset` en las dos, y espera la métrica 31 antes del siguiente corte.

```bash
containerlab tools netem set -t mpls-nos.clab.yml -n NODO_A -i IF_A --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n NODO_B -i IF_B --loss 100
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
containerlab tools netem reset -t mpls-nos.clab.yml -n NODO_A -i IF_A
containerlab tools netem reset -t mpls-nos.clab.yml -n NODO_B -i IF_B
```

| Evento | veth | Detección | Salto en PE1 | Métrica | Mapa |
| --- | --- | --- | --- | --- | --- |
| Cae PE1–P1 | `pe1 eth2` y `p eth1` | BFD, cerca de 1 s | `10.0.14.1%ether4` | 71 | PE1—P1 `caído`. PE1—P2 morado. P2—PE2 morado claro |
| Cae P2–PE2 | `p2 eth2` y `pe2 eth3` | BFD, cerca de 1 s | `10.0.12.1%ether3` | 101 | P2—PE2 `caído`. PE1—P1 azul. P1—PE2 ámbar claro (inferido). La tarjeta de camino dice `Otro camino`: la interfaz de salida es la misma que la del principal |
| Cae P1–PE2 | `p eth2` y `pe2 eth1` | OSPF, unos 40 s. Este enlace no tiene BFD | `10.0.12.1%ether3` | 31 | Sigue el principal. Tras el dead interval, P1—PE2 `caído` y gris |
| Cae PE1–P2 | `pe1 eth3` y `p2 eth3` | OSPF, unos 40 s | `10.0.12.1%ether3` | 31 | Sigue el principal. PE1—P2 `caído` y gris |

**Resultado esperado.** La métrica y el salto de la tabla. Las dos empresas responden `200`. VPNv4 sigue establecido.

**En Grafana.** En los dos primeros cortes la cronología mueve el camino y deja las sucursales en Disponible. En los dos últimos el camino no se mueve; unos 40 s después OSPF baja a `8 / 10` y el mapa marca ese enlace `caído`. La fila BFD de la cronología (P1 hacia P2) no cambia, porque ese enlace no se cortó.

**Wireshark.** Mismo método que CP-11, capturando la veth de salida que predice la tabla (`pe1 eth2` o `pe1 eth3`).

### CP-13. Pérdida de telemetría

**Objetivo.** Comprobar que el tablero distingue una muestra que no llegó de una caída real.

**Terminales.** T1. Navegador.

**Pasos.**

```bash
docker compose -f observabilidad/compose.yml stop colector
sleep 70
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker compose -f observabilidad/compose.yml start colector
```

**Resultado esperado.** La salud sigue en `200`. La L3VPN no depende del colector.

**En Grafana.** Durante los primeros 50 s se sigue viendo la última muestra. Pasado ese plazo, las tarjetas, el mapa y el detalle dicen `Sin datos`, no `Sin respuesta` ni `caído`. El trazo del mapa vuelve al gris por defecto y el texto del SVG queda en `sin datos`. La cronología deja un hueco. Al arrancar el colector, todo vuelve en unos 15–30 s. «Observado al menos desde» empieza de cero: ese reloj lo lleva el colector.

Para ver el estado sin ninguna serie, abre un intervalo anterior a la retención de 6 h, por ejemplo `now-12h` hasta `now-7h`. Ahí también dice `Sin datos`. La cronología muestra «Data does not have a time field» porque no hay muestras que colocar en el eje.

**Wireshark.** No hace falta.

### CP-14. Ensayo de BFD

**Objetivo.** Medir en milisegundos cuánto tarda PE1 en dejar el salto `10.0.12.1` cuando P1–P2 pierde el 100 % del tráfico, con BFD y sin BFD.

**Terminales.** T1, y ninguna otra que esté aplicando `netem`. El script corta, mide, restaura y, al salir, vuelve a pedir `use-bfd=yes` aunque una medición falle. Tarda varios minutos. No lo interrumpas a la mitad si puedes evitarlo; si lo haces, el `finally` igual retira el `netem` y reponen BFD.

**Pasos.**

1. Confirma el punto de partida:

   ```bash
   ros 172.20.22.12 /rest/routing/bfd/session | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    print(f.get("remote-address"), f.get("state"), f.get("desired-tx-interval"), f.get("multiplier"))
'
   ```

   El par `10.0.24.1` tiene que estar `up`.

2. Lanza una pasada con BFD y la pasada sin BFD que el script añade al final:

   ```bash
   python3 scripts/ensayo-bfd.py 1
   ```

   El argumento es el número de repeticiones con BFD. El informe del 2026-12-03 usó 3. Cada repetición con BFD espera el principal, aplica la pérdida, mide hasta ver métrica 71 y restaura. Después apaga `use-bfd`, espera a ver de nuevo la adyacencia Full y la métrica 31, y mide una vez sin BFD.

**Resultado esperado.** Una línea por pasada, con `cambio_ms`, la ruta `('10.0.14.1', '71')` y `salud_A` en 200. Al final, `despues` muestra otra vez `10.0.12.1` y métrica 31, con BFD en `up`.

En la corrida del 2026-12-03:

| Modo | Cambio de ruta | Salud de A | Pérdida en el ping de la ventana |
| --- | --- | --- | --- |
| BFD, tres cortes | 1860 ms, 4665 ms, 2425 ms | 200 con el respaldo ya instalado | 28 %, 84 % y 44 % |
| Sin BFD, adyacencia Full antes del corte | 31191 ms | 200 | el ping sigue durante el dead interval |

Un intento previo de 304 ms no vale: apagar `use-bfd` tira la adyacencia y la ruta ya estaba en el respaldo antes del `netem`. El script ahora espera la adyacencia Full antes de ese corte.

**En Grafana.** El gráfico no sustituye la tabla del script. Con BFD, el camino pasa a `Respaldo` en una o dos muestras de 15 s. Sin BFD, el tramo `Respaldo` dura del orden de 30 s. Mientras el script tiene `use-bfd=no`, las sesiones BFD desaparecen aunque el enlace todavía pase tráfico: la cronología puede marcar Caído antes del `netem`. Es el efecto de quitar la configuración, y el script lo deja escrito en la salida.

**Wireshark.** No hace falta para la medida. Si capturas BFD en `p eth3` antes del corte, el filtro de visualización es `bfd` o `udp.port == 3784`. Durante el `loss 100` esos paquetes dejan de llegar al otro extremo.

### CP-15. Recursos de la VM

**Objetivo.** Ver que el laboratorio cabe en la VM y qué grupo consume más.

**Terminales.** Navegador. T1 para contrastar.

**Pasos.**

1. En Operación, abre «Recursos de la VM». El intervalo se conserva.
2. Cambia el filtro Grupo a `router`, luego a `aplicacion` y a `monitoreo`.
3. En T1:

   ```bash
   free -m
   docker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}'
   ```

**Resultado esperado.** La memoria de la tarjeta de la VM y `free -m` cuentan la máquina entera. Con el laboratorio FRR encendido, esa cifra lo incluye. Con Grupo `router` hay ocho CHR. Con `aplicacion`, las dos PC y los dos servidores. Con `monitoreo`, Grafana, Prometheus y el colector. En reposo, el 2026-12-03, cada CHR usaba unos 314–330 MiB y la VM 5,1 GiB de 31 GiB, con los dos laboratorios encendidos.

**Wireshark.** No hace falta.

### CP-16. Recuperación tras reiniciar un nodo

**Objetivo.** Comprobar que un CE reiniciado vuelve a importar su configuración y que la otra empresa no se entera.

**Terminales.** T1.

**Pasos.**

```bash
docker restart clab-mpls-nos-ce1
docker logs -f clab-mpls-nos-ce1
```

Ctrl+C al ver `RouterOS ready`. CHR en TCG puede tardar más de un minuto. Después:

```bash
sleep 30
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
ros 172.20.22.11 /rest/routing/bgp/session | python3 -c '
import json,sys
for f in json.load(sys.stdin):
    if str(f.get("remote.address","")).startswith("192.168.1.1"):
        print(f.get("established"), f.get("remote.as"))
'
```

**Resultado esperado.** La sesión eBGP de PE1 con AS 65101 vuelve a establecerse. La salud de A responde `200` después de esa sesión. La salud de B responde `200` durante todo el reinicio.

**En Grafana.** Sucursal A pasa a `Sin respuesta` mientras CE1 no tiene la sesión, y vuelve a `Disponible`. eBGP baja a `3 / 4` y regresa a `4 / 4`. Sucursal B no se mueve. El camino del núcleo sigue en `Principal`.

**Wireshark.** No hace falta.

## 6. Guion de demostración

Navegador en Operación, menú cerrado, últimos 15 minutos. T1 lista para el corte. T2 en PE1.

1. **Un minuto en sano.** Sucursal A y B en `Disponible`. Camino `Principal`. OSPF y LDP `10 / 10`, VPNv4 `1 / 1`, eBGP `4 / 4`. En el mapa, PE1—P1 azul, P1—P2 y P2—PE2 azul claro, y di en voz alta que el claro es inferido. Los relojes dicen `hace unos segundos`.
2. **Un clic en OSPF.** Diez filas `Full`. LDP, si lo abres, dice `Sin dato` en el tiempo nativo. «Volver a Operación» regresa con el mismo intervalo.
3. **Un clic en Sucursal A.** La página reúne la sonda, la latencia, la duración y la ruta de `CUST · empresa A`: instalada, con transporte y VPN, salto `10.0.12.1` y ether3.
4. **Corte P1–P2**, pasos 2 y 3 de CP-11. Fija la ventana para que el extremo derecho siga dentro del corte. El camino pasa a `Respaldo`, BFD a `Caído`, OSPF a `8 / 10`, y las dos sucursales siguen en `Disponible`. El mapa pone PE1—P2 en morado y P1—P2 en `caído`.
5. **Restaura** y espera la métrica 31 en T2 antes de cerrar.

```bash
containerlab tools netem set -t mpls-nos.clab.yml -n p -i eth3 --loss 100
containerlab tools netem set -t mpls-nos.clab.yml -n p2 -i eth1 --loss 100
sleep 8
docker exec clab-mpls-nos-pc-a python3 /opt/pedidos/cliente.py salud
docker exec clab-mpls-nos-pc-b python3 /opt/pedidos/cliente.py salud
containerlab tools netem reset -t mpls-nos.clab.yml -n p -i eth3
containerlab tools netem reset -t mpls-nos.clab.yml -n p2 -i eth1
```

## 7. Diagnóstico

| Síntoma | Primera comprobación |
| --- | --- |
| Falta un vecino OSPF | `/routing/ospf/neighbor/print` en los dos extremos. Mira si quedó un `netem`: `docker exec clab-mpls-nos-p tc qdisc show dev eth3` |
| El corte no cambia la métrica | Confirmaste las dos veth, no los nombres `ether`. P1–P2 es `p eth3` y `p2 eth1` |
| `RouterOS ready` no aparece | `docker logs clab-mpls-nos-<nodo>`. Si dice `import FAILED`, el `.rsc` se detuvo a la mitad |
| La salud de A falla y la de B responde | `/ip/route/print where routing-table=CUST` y lo mismo en `CUST_B`. Una ruta en la VRF equivocada mezcla empresas |
| A llega a `10.202.20.10` | Ese `/32` está en `CUST`. No debería |
| Grafana en `Sin datos` con la red sana | `docker compose -f observabilidad/compose.yml ps`. El colector tiene que estar `Up`. Una muestra de más de 50 s también se pinta así |
| El mapa se queda gris con datos en Prometheus | El YAML del Flow Panel tiene que empezar por `---`. Regenera con `construir_dashboard.py` y espera 30 s |
| El navegador se queda cargando el mapa | El YAML del panel no puede contener `${__from}`. Ver [observabilidad/README.md](observabilidad/README.md) |
| Grafana no refleja un cambio del JSON | Espera 30 s y recarga. El archivo lo escribe el generador, no el editor del navegador |
| La captura no ve MPLS | La interfaz es la veth (`eth2` de PE1, no ether3) y el filtro de captura es `ether proto 0x8847`. El filtro de visualización se pone después, al abrir el archivo |

Para retirar el laboratorio sin tocar FRR:

```bash
docker compose -f observabilidad/compose.yml down
containerlab destroy -t mpls-nos.clab.yml --cleanup
```

## 7 bis. Aviso de WhatsApp del NMS

El NMS no forma parte de los casos de la VPN. El proveedor principal de WhatsApp es la Cloud API de Meta, porque CallMeBot llegó al límite diario. El procedimiento, las variables y el comando de un solo mensaje de prueba están en [docs/GUIA_EJECUCION_Y_PRUEBAS.md](docs/GUIA_EJECUCION_Y_PRUEBAS.md) y en [docs/MANUAL_USUARIO.md](docs/MANUAL_USUARIO.md). Desde este directorio:

```bash
docker compose -f nms/compose.yml up -d --build
docker compose -f nms/compose.yml exec nms python probar_whatsapp.py
```

Ese comando no imprime el token. La baja de `pe1 ether3` solo se lanza si Meta aceptó el mensaje de prueba (HTTP 200 y `wamid`). El `trap` del script vuelve a dejar la interfaz activa.

## 8. Resultados medidos

Registro del 2026-12-03 en esta VM. CHR 7.24.5, licencia free, sin KVM anidado. Los valores de etiqueta pueden cambiar en otro despliegue. El patrón (métrica 31/71/101, empresas separadas, PHP en P2) es el que tiene que repetirse.

| Caso | Resultado |
| --- | --- |
| CP-01 | Doce nodos. Cada CHR 314–330 MiB. VM 5,1 GiB de 31 GiB con los dos laboratorios |
| CP-02 | Métrica 31 por `10.0.12.1%ether3`. Diez OSPF en Full |
| CP-03 | Diez LDP operativos, sin uptime nativo. FIB: PE1 impone 19, P1 cambia 19 por 20, P2 entrega `impl-null` |
| CP-04 | `CUST` transporte 19 y VPN 16. `CUST_B` transporte 19 y VPN 17. P1 no tiene las LAN de los clientes |
| CP-06 | A `200` empresa A. B `200` empresa B |
| CP-08 | A recibe ICMP *unreachable* desde `192.168.1.0`. B recibe `200` |
| CP-09 | `10.99.99.0/24` queda `filtered=true` y no entra en `/ip/route`. La regla de prueba se retiró |
| CP-10 | PE1 eth2: 19 + 16 con S=1. P1 eth3: 20 + 16. P2 eth2: solo 16 con S=1 |
| CP-14 | Con BFD: 1860 ms, 4665 ms y 2425 ms, salud 200. Sin BFD, tras ver Full: 31191 ms. Un 304 ms previo no es válido |
| Grafana | `l3vpn_camino_metrica` 31, estado principal, salto `10.0.12.1`, interfaz ether3. 31 sesiones operativas. BFD P1–P2 `up` hacia `10.0.24.1` por ether4 |

El detalle numérico está en [resultados/aceptacion.txt](resultados/aceptacion.txt).

# Observabilidad de la L3VPN en CHR

Grafana es el tablero de operación de `mpls-nos`. TopoViewer sigue mostrando la topología y Wireshark las capturas. Este directorio se levanta y se apaga sin tocar los doce contenedores del laboratorio, y sin tocar el Grafana del laboratorio FRR en el puerto 3000.

La referencia de presentación es [srl-telemetry-lab](https://github.com/srl-labs/srl-telemetry-lab). CHR 7.24.5 no habla gNMI, así que la fuente es Prometheus y un colector de solo lectura. El mapa usa el panel [andrewbmchugh-flow-panel 1.20.1](https://github.com/andymchugh/andrewbmchugh-flow-panel), fijado en `compose.yml`. Grafana sigue en 11.6.3: esa versión del panel declara compatibilidad desde Grafana 10 y se comprobó aquí. No hace falta subir Grafana.

## Qué hay que recrear

| Pieza | Imagen | Dónde está |
| --- | --- | --- |
| Grafana 11.6.3 | `grafana/grafana:11.6.3` | `compose.yml` y `grafana/` |
| Flow Panel 1.20.1 | se instala al arrancar, si falta el directorio | volumen `datos/grafana` |
| Prometheus 3.2.1 | `prom/prometheus:v3.2.1` | `prometheus/prometheus.yml` |
| Colector | `python:3.12-alpine` | `colector/colector.py` |

Prometheus no se publica al anfitrión. Grafana lo consulta en la red de Compose. La retención es de 6 h o 256 MB. Los datos viven en `datos/`, fuera de Git. El tablero se abre sin iniciar sesión, en español y tema oscuro. La clave de administrador queda en `datos/grafana/clave-admin`.

Grafana escucha en `127.0.0.1:3001` de la VM (el contenedor sigue en el puerto 3000 por dentro).

## Arranque y regeneración

Desde `MPLS-EMPRESARIAL-NOS`:

```bash
docker compose -f observabilidad/compose.yml up -d
docker compose -f observabilidad/compose.yml ps
curl -fsS http://127.0.0.1:3001/api/health
```

Los JSON de los tableros no se editan a mano. Después de cambiar `construir_dashboard.py` o `mapa_flujo.py`:

```bash
python3 observabilidad/grafana/construir_dashboard.py
```

Si moviste un nodo en TopoViewer (posiciones, grupos o iconos en
`mpls-nos.clab.yml.annotations.json`), regenera el mapa desde el mismo exportador
Grafana bundle que usa el ejemplo de telemetría. El host no necesita Node: el
script usa un contenedor de Playwright y un checkout de `containerlab-app` en
`~/.cache/mpls-nos-export` (etiqueta `vscode-v0.28.0`, la de la extensión instalada):

```bash
observabilidad/grafana/topologia/exportar-topologia.sh
```

Eso escribe `topologia/mpls-nos.grafana.json`, completa el SVG en `mapa_flujo.py`
(nombres visibles, camino, tasas, clics) y regenera los JSON. Solo reconstruir
sin exportar otra vez: `exportar-topologia.sh --solo-tablero`.

El proveedor de archivos los relee en unos 30 s. Si cambió `colector.py`, que está montado dentro del contenedor:

```bash
docker restart mpls-nos-observabilidad-colector-1
```

Si cambió `compose.yml`, `docker compose -f observabilidad/compose.yml up -d`. Parar la observabilidad sin tocar la L3VPN:

```bash
docker compose -f observabilidad/compose.yml down
```

Las pruebas del colector no necesitan el laboratorio encendido:

```bash
python3 observabilidad/colector/pruebas.py
```

## Los tres tableros

| UID | Página | Qué responde |
| --- | --- | --- |
| `l3vpn-operacion` | Operación de la L3VPN empresarial | ¿El servicio de cada empresa responde? ¿Qué camino usa PE1? ¿Qué cambió en el tiempo? |
| `l3vpn-detalle` | Detalle de protocolos | Sesiones, duraciones, los cinco enlaces, la ruta `10.20.20.0/24`, la latencia y el caudal |
| `l3vpn-enlace` | Detalle del enlace | Interfaces, estado e histórico RX/TX de un enlace del núcleo; se abre desde el mapa |
| `l3vpn-recursos` | Recursos de la VM | CPU y memoria de la VM y de cada contenedor |

Los enlaces de la parte superior conservan el intervalo. `keepTime` de Grafana añade `from`, `to` y la zona horaria (`America/Mexico_City` en los cuatro tableros). Los clics del mapa usan `params: all` del flow panel, que copia la consulta actual. Volver desde Detalle, Enlace o Recursos regresa a la misma ventana, también si es un intervalo histórico fijo.

La portada está pensada para 1440×900 y 1280×800 con el menú lateral cerrado. El mapa ocupa el ancho y altura suficiente para seguir PC-A → CE1 → PE1 → núcleo → PE2 → CE2 → SRV-A y, por separado, el recorrido de B.

### Operación

Cabecera, de izquierda a derecha:

| Tarjeta | Lectura sana | Clic |
| --- | --- | --- |
| Sucursal A y Sucursal B | `Disponible` y la latencia en ms | Sonda, latencia histórica, duración por estado y la ruta de esa VRF. Conserva empresa, intervalo y zona horaria |
| Camino de PE1 a PE2 | `Principal`, el salto `10.0.12.1 · ether3` y el costo `31` | La tabla de ruta, router PE1 |
| OSPF, LDP | `10 / 10` | Sesiones de ese protocolo. El texto `operativas` acompaña al número |
| VPNv4, eBGP | `1 / 1` y `4 / 4` | Sesiones de ese protocolo |

El color acompaña a la palabra. Un protocolo por debajo de su inventario se pone en rojo. El denominador no baja cuando falta un vecino: la excepción se abre en el detalle.

El mapa sale del TopoViewer: los 12 equipos y los 13 enlaces, con los cuatro grupos de empresa y sede. El trazo con flechas es el camino de PE1 a PE2 (azul principal, morado respaldo, ámbar otro); continuo si es el salto instalado en PE1, a rayas si el tramo se infiere. Debajo, la línea del enlace: gris disponible, roja caída, punteada sin datos. Los puertos del núcleo llevan el OSPF de su extremo; un anillo marca el que cuenta RX/TX. «Mostrar tráfico» añade las tasas con unidades adaptativas (bit/s, kbit/s, Mbit/s). Clic en una sede → servicio y VRF; en un router → su detalle; en un enlace del núcleo → `l3vpn-enlace`.

| Trazo | Significado |
| --- | --- |
| Azul `#005aff` | Principal, salto instalado en PE1 |
| Azul claro `#7eb6ff` | Principal, tramo inferido |
| Morado `#6a1b9a` | Respaldo, salto instalado |
| Morado claro `#ce93d8` | Respaldo, tramo inferido |
| Ámbar `#f9a825` | Otro camino, salto instalado |
| Ámbar claro `#ffe082` | Otro camino, tramo inferido |
| Gris | Fuera del camino, sin ruta o sin datos |
| Texto `caído`, `sin datos`, `inferido` | Solo la excepción. Un enlace sano no repite `disponible` |

Con el laboratorio sano, PE1—P1 es un trazo continuo azul (instalado, ether3 hacia `10.0.12.1`). P1—P2 y P2—PE2 son azul claro a rayas, con la palabra `inferido`: PE1 no anuncia esos saltos; se deducen del siguiente salto y de `mpls-nos.clab.yml`. PE1—P2 y P1—PE2 quedan en gris continuo. Las sedes se agrupan por empresa: sucursal a la izquierda, centro de datos a la derecha. Los enlaces de acceso van en línea discontinua y no se miden. Un clic en un router abre sus vecinos. Un clic en un enlace abre sus dos interfaces y el RX/TX del extremo que se mide. Un clic en una sede abre la sonda, la latencia, la duración y la ruta de esa empresa.

Debajo del mapa hay tres edades en una sola fila: Colector, Sondas y Ruta de PE1. Por debajo de 50 s se lee el número. Si una fuente se pasa, esa cifra dice `atrasada`. La cronología queda pegada a esa fila y sincroniza sucursal A, sucursal B, BFD P1—P2 y el camino de PE1. Cada bloque es una muestra de 15 s. Las marcas de anotación siguen en la cronología; sus interruptores no ocupan la barra del tablero. El texto de la marca dice que es la primera muestra de 15 s que detectó el cambio, no el instante del evento.

Las duraciones, las cinco tarjetas de enlace y las gráficas de caudal no están en la portada. Viven en el detalle, que es adonde llevan los clics.

### Detalle

Filtros Empresa, Protocolo, Router y VRF. La VRF de cada empresa vale `CUST · empresa A` o `CUST_B · empresa B`, el mismo nombre que usan las sesiones y la ruta. Un clic en una sucursal fija la empresa y la VRF y abre esta página por arriba, sin aislar un solo panel.

| Bloque | Qué separa |
| --- | --- |
| Sonda HTTP y duración | La empresa elegida: estado, milisegundos y tiempo de cada estado en la ventana |
| Latencia HTTP | La misma empresa, en el tiempo. Un hueco no es 0 ms |
| Ruta 10.20.20.0/24 | La VRF del filtro: estado, etiquetas, salto BGP, siguiente salto e interfaz |
| Tiempo medio por sesión | Operativo, a revisar y sin datos dentro de la ventana |
| Vecinos y sesiones | Una fila por vista local, salvo VPNv4 (una sesión, leída solo en PE1) y eBGP (una sesión por acceso, leída en el PE). OSPF, LDP y BFD cuentan el mismo vecino en cada extremo |
| Tiempo nativo | El reloj que entrega RouterOS. En LDP no existe: la celda dice `Sin dato` |
| Observado al menos desde | El reloj de este colector. Si la fila lleva todo el tiempo en el mismo estado, es una cota inferior. Un reinicio del colector lo pone a cero |
| Cuatro tarjetas de duración | Tiempo de la sucursal, de BFD y del camino dentro de la ventana, y el tiempo sin datos |
| Cinco tarjetas de enlace | Estado, si el enlace está en el camino (`instalado` o `inferido`), las dos interfaces y RX y TX del extremo que se mide |
| Latencia y caudal | La gráfica de latencia queda con la empresa. Debajo, RX y TX de los cinco enlaces del núcleo |

Una interfaz sin contador muestra `Sin medición`. Una serie vencida (más de 50 s, 120 s en recursos) muestra `Sin datos`. El caudal se lee en un solo extremo: PE1 eth2 (PE1—P1), PE1 eth3 (PE1—P2), P1 eth3 (P1—P2), P2 eth2 (P2—PE2) y P1 eth2 (P1—PE2). No se suma el otro extremo. La leyenda dice enlace, extremo, interfaz y sentido.

### Recursos

CPU y memoria de toda la VM, y debajo las de cada contenedor filtradas por grupo (router, aplicacion, monitoreo). Con el laboratorio FRR encendido, la memoria de la VM lo incluye. 100 % de CPU en un contenedor es un núcleo. El muestreo es de 45 s.

## De dónde sale cada cifra

```mermaid
flowchart LR
  ROS["REST de CHR<br/>172.20.22.11–14"] --> COL["colector.py<br/>cada 15 s"]
  VETH["bytes de una veth<br/>por enlace"] --> COL
  S["cliente.py salud<br/>en pc-a y pc-b"] --> COL
  H["/proc y Docker<br/>cada 45 s"] --> COL
  COL -->|"/metrics :9105"| PR["Prometheus<br/>6 h"]
  PR --> G["Grafana :3001"]
```

| Cifra | Origen |
| --- | --- |
| OSPF, LDP, BFD, VPNv4, eBGP, VRF y camino | REST de RouterOS en los cuatro routers del núcleo. El colector no cambia la configuración |
| Salud y latencia de A y B | `cliente.py salud` dentro de `pc-a` y `pc-b`, origen `10.10.10.10`, destino `10.20.20.10:8080/salud`. Disponible exige HTTP 200 y la empresa de esa sonda |
| RX y TX | Contadores de la veth del contenedor, no de RouterOS. Un extremo por enlace |
| Tramo después del primer salto de PE1 | Inferido. PE1 publica el siguiente salto y la interfaz; el resto del recorrido sale de la topología |
| CPU y memoria | `/proc` del invitado y la API de Docker |

El camino se clasifica con la métrica de RouterOS, que incluye el costo 1 de la loopback: 31 principal, 71 respaldo, 101 otro camino. Una métrica 101 que sigue saliendo por ether3 es PE1 → P1 → PE2, no el principal.

BFD en la cronología es la sesión de P1 hacia `10.0.24.1` por ether4. En esta versión negocia 200 ms, 200 ms y multiplicador 5. El objeto de configuración no admite el temporizador 300 ms × 3 de FRR.

## Si editas el mapa

`mapa_flujo.py` genera el SVG y el YAML del Flow Panel. Dos detalles de la versión 1.20.1 rompen el dibujo si se pierden:

- El YAML tiene que empezar por `---`. Si empieza por `cellIdPreamble:`, el plugin lo trata como una URL y las celdas se quedan en gris.
- El YAML no puede contener `${__from}` ni otras variables de Grafana. El plugin reevalúa la plantilla en cada refresco y, al cambiar el texto, dispara consultas sin parar. `params: all` copia `from`, `to` y la zona horaria en el momento del clic.

Los identificadores del dibujo (`pe1-p1`, `p1-p2`, `p2-pe2`, `pe1-p2`, `p1-pe2`, y los de cada router y sede) son los mismos que unen el inventario, las interfaces y las series.

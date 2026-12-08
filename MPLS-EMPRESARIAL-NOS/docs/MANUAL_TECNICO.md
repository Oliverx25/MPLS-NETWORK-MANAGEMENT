# Manual técnico

Complementa [GLOSARIO_Y_EXPLICACION.md](../GLOSARIO_Y_EXPLICACION.md) y [docs/SNMP.md](SNMP.md). Describe el proceso que se añadió, no la VPN.

## Proceso

Un solo proceso Python. `app.py` arranca el sondeo en un hilo daemon y después sirve Dash. Los callbacks leen la última instantánea; no consultan SNMP. El intervalo por defecto es 5 s (`NMS_INTERVALO`). La concurrencia es 8, una consulta por CHR a la vez.

Módulos en `nms/`:

| Módulo | Responsabilidad |
| --- | --- |
| `config.py` | Lee el entorno y `nms/.env` sin pisar variables ya definidas. `__repr__` no imprime la comunidad ni los tokens. |
| `inventory.py` | Única fuente de nodos, enlaces e IP: `mpls-nos.clab.yml`. `topology-data.json` solo marca desplegado o no. Rol, empresa y sede salen de una tabla por nombre. |
| `topology.py` | Posiciones de `mpls-nos.clab.yml.annotations.json`, layout `preset`. Cada ciclo actualiza clases. |
| `snmp_manager.py` | PySNMP 7 (`v3arch`), OID numéricos, caché de `ifIndex` por `ifName`/`ifDescr`, tasas por delta. |
| `poller.py` | Ciclo, estados de interfaz y una línea de registro por muestra, sin la comunidad. |
| `link_monitor.py` | Correlación de los dos extremos. Un agente mudo deja el nodo `UNREACHABLE` y no marca todas sus interfaces `DOWN`. |
| `incident_manager.py` | Confirmación por muestras consecutivas, un incidente por enlace, recuperación y aviso. |
| `database.py` | SQLite en `nms/datos/nms.sqlite` (WAL). El registro no depende de Twilio. |
| `notifier.py` | Twilio separado. Sin `WHATSAPP_ENABLED=true` y sin las cuatro variables, modo prueba. Entregado solo si el estado es `delivered` o `read`. |

## Inventario y extremos

Containerlab admite el extremo como cadena (`pe1:ether3`) o como mapa (`node`, `interface`, y a veces `mac`). El YAML vivo usa el mapa en los enlaces con MAC fija (`type: veth`). `inventory.py` acepta las dos formas. La MAC no entra al identificador del enlace. El identificador ordena los extremos: `p:ether2--pe1:ether3`.

Un nodo CHR que no esté en la tabla queda con rol `desconocido` y con SNMP. Un nodo Linux desconocido no recibe un agente inventado.

## SNMP

Comunidad `mpls-ro`, UDP 161, VRF `mgmt`, escritura deshabilitada. La restricción de origen es la lista `addresses=172.20.22.0/24` de la comunidad, `vrf=mgmt` y una regla de input que descarta UDP/161 de otro origen. RouterOS 7.24.5 no publica un servicio llamado `snmp` en `/ip service`; el `.rsc` no hace `/ip service set snmp`. La comunidad `public` queda deshabilitada.

OID usados, todos numéricos:

| Objeto | OID |
| --- | --- |
| sysDescr | `1.3.6.1.2.1.1.1.0` |
| sysUpTime | `1.3.6.1.2.1.1.3.0` |
| sysName | `1.3.6.1.2.1.1.5.0` |
| ifName | `1.3.6.1.2.1.31.1.1.1.1` |
| ifAdminStatus | `1.3.6.1.2.1.2.2.1.7` |
| ifOperStatus | `1.3.6.1.2.1.2.2.1.8` |
| ifHCInOctets / ifHCOutOctets | `1.3.6.1.2.1.31.1.1.1.6` y `.10` |
| ifInOctets / ifOutOctets | `1.3.6.1.2.1.2.2.1.10` y `.16`, solo si faltan los de 64 bits |

En la prueba, `ifHCInOctets` respondió Counter64 en los ocho routers. El código conserva el camino de 32 bits y marca discontinuidad si el contador retrocede; no se usó en el laboratorio. La tasa es delta de octetos por delta de tiempo. La primera muestra no tiene tasa. Un salto atrás de `sysUpTime` anula el intervalo.

Estados de interfaz: `UP`, `DOWN`, `ADMIN_DOWN` (admin = 2), `DEGRADED`, `UNKNOWN`, `UNREACHABLE`. En un enlace con los dos extremos SNMP gana el estado de mayor prioridad (`ADMIN_DOWN` por encima de `DOWN`). Con un solo extremo SNMP se usa ese extremo y el alcance queda en `un_extremo`.

## Incidentes

`NMS_MUESTRAS_INCIDENTE` vale 3. Un fallo suma una muestra; una muestra sana pone el contador de fallo a cero. Al llegar al umbral se inserta la fila y se pide el aviso. La recuperación exige el mismo número de muestras sanas. La clave es `enlace:<id>` o `dispositivo:<nombre>`. El índice único impide dos abiertos con la misma clave.

`ether1`, `lo` y `loopback` no se vigilan. Los clientes no abren un incidente de dispositivo porque no tienen SNMP.

El aviso se guarda en `avisos` con la fase (`deteccion` o `recuperacion`), el texto, el SID si lo hubo, el estado de la solicitud y si se consideró entregado. Un fallo de Twilio no borra el incidente.

## Contenedor

`nms/compose.yml`, proyecto `mpls-nos-nms`:

- Imagen construida en el sitio, `mpls-nos-nms:local`.
- Puerto `127.0.0.1:8050:8050`. Dentro, `NMS_HOST=0.0.0.0`.
- Red `gestion` externa, nombre `mpls-nos-mgmt`. En la prueba el contenedor obtuvo `172.20.22.3`, que cae en la subred autorizada por la comunidad.
- Montajes de solo lectura del YAML y de las anotaciones. `nms/datos` para SQLite. Sin `docker.sock`.
- `env_file` de `.env` opcional. Las variables de `environment` fijan las rutas del contenedor y pisan un `NMS_TOPOLOGIA` relativo pensado para el anfitrión.
- Healthcheck: `urllib` a `http://127.0.0.1:8050/`, periodo de arranque 25 s.

`docker compose -f nms/compose.yml down` quita el contenedor del proyecto. La red es externa, así que ese `down` no la borra y no hace prune.

## Scripts

| Script | Qué hace |
| --- | --- |
| `verificar-prerrequisitos.sh` | Docker, Containerlab, imágenes, YAML, compose del NMS y los cinco tests de fragmentos. Avisa si faltan `snmpget` y `snmpwalk`. No para contenedores. |
| `desplegar-mpls-nos.sh` | Deploy de este `mpls-nos.clab.yml` si el laboratorio vivo no pertenece a otro árbol, espera `RouterOS ready`, sube observabilidad y hace `docker compose -f nms/compose.yml up -d --build`. |
| `destruir-mpls-nos.sh` | Baja observabilidad y el NMS, destruye solo una topología cuyo `name` es `mpls-nos`, y comprueba que el número de `clab-mpls-empresa-*` no cambió. Sin prune. |
| `simular-falla-pe1-ether3.sh` | `POST /rest/interface/set` deshabilita `pe1 ether3`. El `trap` la habilita al salir. `ESPERA_CAIDA` (entero, por defecto 0) duerme con la interfaz apagada para el umbral del NMS. La comprobación de estado es `snmpget` de admin y oper. |

`scripts/lib/snmp.sh` usa el cliente del anfitrión si existe. Si no, crea `mpls-nos-snmp-tmp` con `--network host`, instala `net-snmp-tools` y lo borra en `snmp_limpiar`. El origen queda en `172.20.22.1`. Ese contenedor no es el agente.

`scripts/lib/ros.sh` lee `ROS_USUARIO` y `ROS_CLAVE` (por defecto `admin` / `admin`, los mismos que ya usa el colector) y no imprime la clave.

## DHCP y NAT, en corto

El fragmento canónico está en `configs/dhcp/` y `configs/nat/`. El archivo que Containerlab importa sigue siendo `configs/*.rsc`; `tests/infra/test_fragmentos_rsc.py` comprueba que no se separen. Concesión 10 minutos, DNS igual al gateway, reserva de la MAC del enlace. `scripts/arranque-cliente.sh` pide la dirección con `udhcpc` y el hook no instala ruta por defecto en `eth1`. `inet` arranca con `ip_forward=0`, `203.0.113.10/24` en eth1 y `198.51.100.10/24` en eth2.

## Lo que este diseño deja fuera

SNMPv3, traps y SNMP SET no están implementados. La recomendación de `authPriv` está en `docs/SNMP.md` y no hay usuario ni claves en el repositorio. El envío real de WhatsApp no se ejecutó. El T1 espontáneo de DHCP (300 s) no se esperó. El paquete `snmp` del anfitrión no se instaló. El mapa de Grafana no incluye `inet`.

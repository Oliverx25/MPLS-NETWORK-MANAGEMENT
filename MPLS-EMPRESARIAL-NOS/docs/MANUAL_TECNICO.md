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
| `notifier.py` | Elige el proveedor con `WHATSAPP_PROVIDER`. Meta es el principal de este despliegue. CallMeBot y Twilio quedan como alternativas y no respaldan a Meta. HTTP 200 con `wamid` es aceptación, no entrega. |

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

El aviso se guarda en `avisos` con la fase (`deteccion` o `recuperacion`), el texto, el identificador si lo hubo (`sid`, y en Meta el `wamid`), el estado de la solicitud y si se consideró entregado. Un fallo de Meta no borra el incidente ni detiene el sondeo.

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

## Notificaciones WhatsApp

`crear_notificador` lee el entorno y no imprime secretos. `WHATSAPP_ENABLED` distinto de `true` deja el canal en modo prueba. Si `WHATSAPP_PROVIDER` está vacío, el orden anterior se conserva: CallMeBot cuando hay apikey y teléfono; si no, Meta; si no, Twilio; si no, Telegram. Con `WHATSAPP_PROVIDER=meta` solo habla Meta. Si faltan `META_ACCESS_TOKEN`, `META_PHONE_NUMBER_ID` o `META_WHATSAPP_TO`, se registra el nombre de la variable y el sondeo SNMP sigue. `META_API_VERSION` vale `v21.0` cuando no está definida. `META_WABA_ID` se reconoce y no hace falta para el POST de texto.

El POST es `https://graph.facebook.com/{META_API_VERSION}/{META_PHONE_NUMBER_ID}/messages`, con `Authorization: Bearer` y un JSON `type=text`, `preview_url` en falso y `to` tomado de `META_WHATSAPP_TO`. No hay SDK de Meta: el cliente es la biblioteca estándar. El timeout de conexión es 5 s y el de lectura 10 s. Se reintenta, con una pausa corta, un fallo de conexión, un HTTP 5xx o un 429 (y los códigos de límite 4, 17, 32, 613, 80007, 130429, 131048 y 131056). No se reintenta un timeout de lectura, ni un 401, ni el código 190, ni el código 10 (el token no puede ver esa cuenta de WhatsApp Business), ni un destinatario rechazado (131026, 131030 y equivalentes), ni la ventana de 24 h (131047). El código 10 nombra el WABA aunque la ruta lleve solo `META_PHONE_NUMBER_ID`: el token temporal tiene que salir de la misma app que posee ese número, con permiso `whatsapp_business_messaging`. El registro guarda estado HTTP, `error.code`, `error.message` y `fbtrace_id` si viene. No guarda el token ni el encabezado.

Estados que quedan en SQLite: `pendiente` antes de enviar, `aceptada` si Meta devolvió `messages[0].id`, `fallo` u otra clasificación (`autenticacion`, `destinatario`, `limite`, `politica`, `timeout_lectura`) si no, y `modo_prueba` si no hay envío. `entregado` solo se pone cuando hay evidencia de entrega al teléfono. Meta no la da en esta integración: no hay webhook. CallMeBot sigue marcando entregado cuando su API acepta el texto. Twilio solo con `delivered` o `read`.

El mensaje de prueba, una sola vez, es `python probar_whatsapp.py` dentro del contenedor. El texto fijo es «Integración exitosa» y el destino es el de la configuración.

## Lo que este diseño deja fuera

SNMPv3, traps y SNMP SET no están implementados. La recomendación de `authPriv` está en `docs/SNMP.md` y no hay usuario ni claves en el repositorio. No hay plantillas de WhatsApp ni webhook de estados: fuera de la ventana de 24 horas el texto libre se rechaza y un HTTP 200 no prueba que el teléfono lo mostró. El token temporal de Meta caduca. El T1 espontáneo de DHCP (300 s) no se esperó. El paquete `snmp` del anfitrión no se instaló. El mapa de Grafana no incluye `inet`.

# Pruebas del NMS contra el laboratorio vivo

Fecha: 2026-12-07. El laboratorio `mpls-nos` ya estaba arriba, desplegado desde `/home/oliverx25/MPLS-NETWORK-MANAGEMENT/MPLS-EMPRESARIAL-NOS/mpls-nos.clab.yml`, con Grafana en `127.0.0.1:3001` (`database: ok`, versión `11.6.3`). No se ejecutó `containerlab deploy` ni `containerlab destroy` en esta pasada. `clab-mpls-empresa-*` seguía en 12 contenedores. No se hizo `docker system prune`.

El NMS no se había arrancado en el redespliegue de infraestructura: `docs/PRUEBAS_INFRA.md` deja constancia de que el script detectó `nms/compose.yml` y no lo levantó. Esta pasada solo construyó y arrancó ese compose.

## Arranque

```bash
cd /home/oliverx25/MPLS-NETWORK-MANAGEMENT/MPLS-EMPRESARIAL-NOS
docker compose -f nms/compose.yml up -d --build
```

La imagen `mpls-nos-nms:local` se construyó desde `nms/Dockerfile` (`python:3.12-slim`). `pip` instaló las ruedas de `nms/requirements.txt` (Dash 2.18.2, dash-cytoscape 1.0.2, PySNMP 7.1.35). No hizo falta un paquete de sistema extra dentro del contenedor.

El primer proceso salió con código 1. El registro, a las 23:55:28 UTC:

```text
ValueError: El enlace menciona el nodo desconocido {'node'
```

El YAML vivo escribe algunos extremos como mapa (`node`, `interface`, `mac`) porque Containerlab 0.83 solo aplica la MAC así. El inventario solo partía la cadena `nodo:interfaz`. Se aceptaron las dos formas en `nms/inventory.py`, se añadió `test_extremo_en_forma_de_mapa_conserva_nodo_e_interfaz` y se reconstruyó la imagen.

Pruebas unitarias dentro de la imagen ya reconstruida:

```bash
docker run --rm --entrypoint pytest mpls-nos-nms:local -q --tb=line tests
```

Resultado: `36 passed, 1 warning in 0.98s`. El aviso es el de Dash sobre `pytest_addhooks`, no un fallo. Antes de este arreglo el árbol tenía 35 pruebas; la número 36 cubre el mapa de extremos.

Tras el segundo `up -d --build`, `docker compose -f nms/compose.yml ps` mostró `mpls-nos-nms-nms-1` en estado `Up (healthy)` con `127.0.0.1:8050->8050/tcp`. La dirección en `mpls-nos-mgmt` fue `172.20.22.3`. Los bind montados fueron el YAML, las anotaciones y `nms/datos`. No aparece `docker.sock`.

## HTTP

```bash
curl -sS -D - -o /tmp/nms-home.html http://127.0.0.1:8050/
curl -sS -o /tmp/nms-layout.json -w 'layout HTTP %{http_code} bytes %{size_download}\n' http://127.0.0.1:8050/_dash-layout
```

La raíz respondió, a las 23:56:54 GMT:

```text
HTTP/1.1 200 OK
Server: Werkzeug/3.0.6 Python/3.12.16
Content-Type: text/html; charset=utf-8
Content-Length: 4053
```

Ese HTML es la cáscara de Dash (`NMS mpls-nos` en el título). Los nodos van en `/_dash-layout`, que respondió HTTP 200 y 17381 bytes. Ahí están los trece nodos del YAML: `pe1`, `p`, `pe2`, `p2`, `ce1`, `ce2`, `ce-b1`, `ce-b2`, `pc-a`, `srv-a`, `pc-b`, `srv-b` e `inet`, más los grupos de sede. `inet` queda etiquetado como externo y sin SNMP. Los clientes también quedan sin agente. El panel se leyó con `POST /_dash-update-component` seleccionando `pe1` (HTTP 200, 21411 bytes). El texto del panel, consulta `2026-12-07T23:57:05+00:00`:

```text
SNMP operativo · sysName pe1 · uptime 0h 18m 59s
RouterOS CHR 7.24.5 (stable)
ether3  operativo  up  up  551 951 bytes rx  549 303 bytes tx  64 bits
```

`ether2`, `ether4`, `ether5`, `ether1` y `lo` también salieron operativas, contador de 64 bits. Incidentes abiertos en ese momento: ninguno. El registro del contenedor, en la misma ventana, anotó GET de la hoja de estilo, de los paquetes de Dash y de `/_dash-layout` con HTTP 200 desde `172.20.22.1`.

Más tarde, con el incidente ya cerrado, el navegador abrió `http://127.0.0.1:8050/`. El título era `NMS mpls-nos`. El texto de la página, con última actualización `2026-12-08T00:05:30+00:00`, decía estado `operativo`, 8 administrables, 8 disponibles, 15 enlaces activos, 0 afectados y 0 incidentes abiertos. La tabla mostraba el incidente 1 en `recuperado`, tipo `admin_down`, enlace `p:ether2--pe1:ether3`, duración 35 s, y en WhatsApp «detección: modo prueba, no enviado · recuperación: modo prueba, no enviado». El mapa es un canvas; en esa vista se leen los trece nodos, `inet` incluido, con los routers en operativo. No se hizo clic en un nodo desde el navegador: el panel de PE1 es el del callback de arriba.

## Sondeo real

El intervalo por defecto es 5 s. Entre `2026-12-07T23:56:00+00:00` y `2026-12-07T23:57:40+00:00` el registro repitió la misma línea de línea base, una por ciclo. Ejemplo de las 23:56:03 UTC:

```text
Sondeo SNMP 2026-12-07T23:56:00+00:00: ce-b1:ce-b1 ce-b2:ce-b2 ce1:ce1 ce2:ce2 p:p p2:p2 pe1:pe1 pe2:pe2 pe1.ether3 ifIndex=4 admin=1 oper=1 estado=UP
```

Los ocho `sysName` coinciden con el nombre del nodo. PE1 está alcanzable. `ether3` es el ifIndex 4, admin 1, oper 1, estado `UP`, después de la restauración hecha en la prueba de infraestructura. No hubo líneas `SNMP sin respuesta`. SQLite, antes de la falla, tenía 0 incidentes (`nms/datos/nms.sqlite`).

## Falla y restauración de pe1 ether3

El umbral es `NMS_MUESTRAS_INCIDENTE=3`. Con el intervalo de 5 s, la comprobación SNMP inmediata del script no alcanza para abrir y cerrar. Se usó la espera documentada, sin cambiar el umbral:

```bash
ESPERA_CAIDA=35 bash scripts/simular-falla-pe1-ether3.sh
```

Inicio 2026-12-07T23:57:45Z, fin 2026-12-07T23:58:25Z, código de salida 0. El contenedor efímero instaló `net-snmp-tools` 5.9.5.2 y el script lo borró al salir (`mpls-nos-snmp-tmp` no quedó en `docker ps -a`). Salida relevante:

```text
ifIndex de ether3: 4
admin: .1.3.6.1.2.1.2.2.1.7.4 = INTEGER: 2
oper: .1.3.6.1.2.1.2.2.1.8.4 = INTEGER: 2
ether3 permanece apagada 35 s para el umbral del NMS
restaurando pe1 ether3
3 packets transmitted, 3 packets received, 0% packet loss
ttl=60, rtt 3.189 / 5.317 / 7.125 ms
```

En esta ejecución el ping posterior a la restauración fue 3/3. La pérdida de 1 de 3 pertenece a la pasada de `docs/PRUEBAS_INFRA.md`, no a esta.

El sondeo pasó a `admin=2 oper=2 estado=ADMIN_DOWN` desde la muestra `2026-12-07T23:57:50+00:00` hasta `2026-12-07T23:58:20+00:00` (siete ciclos). La muestra `2026-12-07T23:58:25+00:00` ya volvió a `admin=1 oper=1 estado=UP`, y las siguientes también.

SQLite, incidente 1:

| Campo | Valor |
| --- | --- |
| clave | `enlace:p:ether2--pe1:ether3` |
| tipo | `admin_down` |
| severidad | `advertencia` |
| interfaz | `pe1:ether3` |
| enlace | `p:ether2--pe1:ether3` |
| estado observado al abrir | `ADMIN_DOWN` |
| detalle al abrir | `pe1:ether3=ADMIN_DOWN; p:ether2=UP; alcance=ambos_extremos` |
| inicio | `2026-12-07T23:58:02+00:00` |
| recuperación | `2026-12-07T23:58:37+00:00` |
| duración | 35.0 s |
| estado final | `recuperado` |
| aviso de detección y de recuperación | `modo_prueba`, `entregado=0`, sin SID |

El texto guardado en `avisos` empieza por `NMS mpls-nos · INCIDENTE` y el de recuperación por `NMS mpls-nos · RECUPERACIÓN`, con `Detección: SNMP` y `Duración: 35 s`. No se declara entrega de WhatsApp: no hay credenciales Twilio y `WHATSAPP_ENABLED` no está en `true`.

En la muestra que abrió el incidente, el extremo `p:ether2` seguía en `UP`. El enlace igual se clasificó `ADMIN_DOWN` porque el admin de `pe1 ether3` pesa más. `ether3` quedó encendida: las muestras desde `2026-12-07T23:58:25+00:00` la muestran `UP`.

## Lo que sigue en marcha

Al cerrar esta nota, `mpls-nos-nms-nms-1` seguía healthy en `127.0.0.1:8050` y Grafana seguía respondiendo en `127.0.0.1:3001`. El mapa de Grafana no se regeneró y no incluye `inet`.

# Guía de ejecución y pruebas — SNMP, DHCP, NAT y NMS

Esta guía dice qué se ejecutó el 2026-12-07 en este árbol y cómo repetirlo. El despliegue largo de la VPN, las terminales y los filtros de Wireshark siguen en [GUIA_EJECUCION_Y_PRUEBAS.md](../GUIA_EJECUCION_Y_PRUEBAS.md). No se copian aquí. Los números medidos están en [AUDITORIA_INICIAL.md](AUDITORIA_INICIAL.md), [PRUEBAS_INFRA.md](PRUEBAS_INFRA.md) y [PRUEBAS_NMS.md](PRUEBAS_NMS.md). La matriz está en [MATRIZ_PRUEBAS.md](MATRIZ_PRUEBAS.md).

Directorio de trabajo:

```bash
cd /home/oliverx25/MPLS-NETWORK-MANAGEMENT/MPLS-EMPRESARIAL-NOS
```

El laboratorio FRR `clab-mpls-empresa-*` (gestión `172.20.21.0/24`) no se para, no se modifica y no se usa como fuente de estas medidas.

## Prerrequisitos

```bash
bash scripts/verificar-prerrequisitos.sh
```

El 2026-12-07 respondió `ok` para Docker, Containerlab 0.83.0, Python 3.12.3, curl, las imágenes `mikrotik/chr:7.24.5` y `python:3.12-alpine`, los dos compose y el Dockerfile del NMS. Avisó que `snmpget` y `snmpwalk` no están en el anfitrión. `tcpdump` y `nsenter` sí. Contó 12 contenedores `clab-mpls-empresa`. Los cinco tests de `tests/infra/test_fragmentos_rsc.py` salieron `OK`.

`sudo apt-get install snmp` no se pudo completar: `sudo: a password is required`. Para repetir las consultas sin ese paquete, `scripts/lib/snmp.sh` levanta un contenedor efímero `python:3.12-alpine` con `net-snmp-tools` 5.9.5.2 y `--network host`, y lo borra al terminar.

## Desplegar la infraestructura

Hecho una vez, desde este repositorio, con el procedimiento de [PRUEBAS_INFRA.md](PRUEBAS_INFRA.md):

```bash
docker compose -f observabilidad/compose.yml down
containerlab destroy -t /home/oliverx25/L3VPN-over-MPLS/MPLS-EMPRESARIAL-NOS/mpls-nos.clab.yml --cleanup
containerlab deploy -t mpls-nos.clab.yml
docker compose -f observabilidad/compose.yml up -d
```

Los ocho CHR escribieron `chr-launch: RouterOS ready` y ninguno mostró `startup config import FAILED`. En esa pasada `nms/compose.yml` ya existía y el script de entonces no lo arrancó. Hoy `scripts/desplegar-mpls-nos.sh` sí lo arranca al final. Si los CHR ya están sanos y la etiqueta `clab-topo-file` de `clab-mpls-nos-pe1` apunta a este YAML, no hace falta repetir el deploy: se levanta solo el NMS.

## SNMP

Las consultas salieron del contenedor efímero, origen `172.20.22.1`. Comunidad `mpls-ro`.

```bash
# El script de falla prepara el cliente, lee ifName e ifAdmin/ifOper y restaura.
bash scripts/simular-falla-pe1-ether3.sh
```

Resultado guardado en `docs/evidencias/snmp.txt` y `docs/evidencias/falla-ether3.txt`, y resumido en [PRUEBAS_INFRA.md](PRUEBAS_INFRA.md):

- `sysName` de `172.20.22.11`–`.14`: pe1, p, pe2, p2. De `.21`–`.24`: ce1, ce2, ce-b1, ce-b2.
- La comunidad `public` contra PE1: `Timeout: No Response from 172.20.22.11`.
- En PE1, `ether3` es ifIndex 4. `ifHCInOctets` es Counter64 en los ocho.
- Con `ether3` deshabilitada, admin y oper fueron `INTEGER: 2`. El `trap` la restauró. El primer ping de `pc-a` a `10.20.20.10` fue 2 respuestas de 3. El siguiente, con OSPF otra vez en `Full`, fue 3/3, ttl 60.

## DHCP

Los cuatro clientes quedaron con la reserva, máscara `255.255.255.0`, gateway y DNS del gateway, concesión 600 s, y la ruta por defecto siguió en `eth0` hacia `172.20.22.1`. La API respondió `{"empresa":"A","estado":"ok"}` desde `pc-a` y `{"empresa":"B","estado":"ok"}` desde `pc-b`. `pc-a` hacia `10.202.20.10`: 2 enviados, 0 respuestas. `pc-b` hacia ese `/32`: 2/2, ttl 60.

Capturas en `docs/evidencias/`:

- `dora-pc-a.pcap` (1456 bytes): Discover, Offer, Request y ACK, provocados al reiniciar `udhcpc`.
- `renovacion-pc-a.pcap` (740 bytes): Request y ACK. Se pidió con `SIGUSR1` a `udhcpc`. No se esperó el T1 de 300 s. No hay Discover en esa captura.

Para repetir el DORA hay que reiniciar el cliente DHCP de `pc-a` y capturar en su eth1. Para el T1 espontáneo habría que dejar la concesión viva 300 s y capturar sin enviar `SIGUSR1`. Eso no se hizo.

## NAT

`wget` desde `pc-a` a `http://203.0.113.10/` y desde `pc-b` a `http://198.51.100.10/`. El contador de la regla de ce1 pasó de 0 a 1 paquete / 60 bytes con el primer `wget` y no se movió con 3 ping a `10.20.20.10`. El mismo patrón en ce-b1. `pc-a` hacia `http://198.51.100.10/` agotó el tiempo. PE1 no tiene rutas `203.0.113` ni `198.51.100`. `inet` tiene `ip_forward=0`.

Capturas: `nat-lan-pc-a.pcap` y `nat-inet-eth1.pcap` (secuencia TCP `608110717`, HTTP 200; en la LAN el origen es `10.10.10.10` y en inet es `203.0.113.1`). `nat-lan-pc-b.pcap` y `nat-inet-eth2.pcap` (secuencia `891815196`; en inet el origen es `198.51.100.1`). `mpls-sin-nat-inet.pcap` mide 24 bytes: solo la cabecera pcap, sin paquetes. El detalle está en [PRUEBAS_INFRA.md](PRUEBAS_INFRA.md).

## NMS

Con el laboratorio ya sano:

```bash
docker compose -f nms/compose.yml up -d --build
curl -fsS -D - -o /dev/null http://127.0.0.1:8050/
curl -fsS http://127.0.0.1:3001/api/health
docker logs mpls-nos-nms-nms-1 2>&1 | grep 'Sondeo SNMP'
docker compose -f nms/compose.yml exec nms python probar_whatsapp.py
```

`probar_whatsapp.py` envía un solo mensaje por el proveedor activo. Con `WHATSAPP_PROVIDER=meta` el destino es `META_WHATSAPP_TO`. No imprime el token. Si Meta responde HTTP 200 y un `wamid`, la solicitud quedó aceptada; la llegada al teléfono la confirma quien recibe. Si falta `META_ACCESS_TOKEN`, el comando sale con error y no llama a Graph: el sondeo SNMP sigue. No repetir el envío. La caída de `pe1 ether3` solo se hace después de esa aceptación:

```bash
ESPERA_CAIDA=35 bash scripts/simular-falla-pe1-ether3.sh
```

Hay que esperar varios ciclos de 5 s antes de la falla, para tener línea base, y otros tres ciclos sanos después de la restauración para que el incidente pase a `recuperado`. La lectura de SQLite:

```bash
python3 - << 'PY'
import sqlite3
c = sqlite3.connect("nms/datos/nms.sqlite")
for fila in c.execute("select id, estado, tipo, enlace, inicio, recuperacion, duracion_segundos, notificacion_deteccion, sid_deteccion, entregado_deteccion, notificacion_recuperacion, sid_recuperacion, entregado_recuperacion from incidentes"):
    print(fila)
PY
```

Lo medido el 2026-12-07 está copiado en [PRUEBAS_NMS.md](PRUEBAS_NMS.md): HTTP 200, ocho `sysName`, `pe1.ether3` ifIndex 4 en `UP` antes de la falla, incidente 1 abierto a las 23:58:02Z y recuperado a las 23:58:37Z (35 s), avisos en modo prueba con `entregado=0`. En esa ejecución el ping posterior fue 3/3. `ether3` quedó `UP`. El NMS se dejó corriendo. Grafana siguió en el puerto 3001.

Pruebas unitarias, dentro de la imagen:

```bash
docker run --rm --entrypoint pytest mpls-nos-nms:local -q --tb=line tests
```

Resultado de la pasada del 8 de diciembre por la noche, dentro de la imagen y con el código montado: `72 passed` en `nms/tests`. Los cinco fragmentos de `tests/infra/test_fragmentos_rsc.py` también pasaron.

## Apagar solo este laboratorio

```bash
bash scripts/destruir-mpls-nos.sh
```

Baja el proyecto `mpls-nos-nms` y el de observabilidad, destruye únicamente una topología `name: mpls-nos` y comprueba que el número de contenedores `clab-mpls-empresa-*` no cambió. No ejecuta prune. En esta pasada de cierre no se destruyó el laboratorio: el NMS quedó arriba.

## Evidencias que faltan

El comando y lo que debería verse están en la checklist de [MATRIZ_PRUEBAS.md](MATRIZ_PRUEBAS.md). Resumen: pegar `META_ACCESS_TOKEN` en `nms/.env` (el temporal caduca), confirmar en el teléfono el mensaje de prueba y, solo entonces, la caída de `pe1 ether3`; la renovación DHCP esperando el T1 de 300 s; `sudo apt-get install snmp` cuando haya contraseña; regenerar el mapa de Grafana para que aparezca `inet`; y el PDF del reporte si se instala `pandoc` o `weasyprint`. En este anfitrión `command -v pandoc` y `command -v weasyprint` no devolvieron ruta.

# Plan de implementación — infraestructura de mpls-nos

Este documento cubre la infraestructura y, desde el cierre del 2026-12-07, también el arranque del NMS contra el laboratorio vivo. La aplicación ya estaba en `nms/`. Aquí se integró su compose, se corrigió la lectura de los extremos en forma de mapa y se documentó lo medido. No hubo commit ni push.

El laboratorio vivo se llama `mpls-nos`. El paralelo `mpls-empresa` (FRR, `172.20.21.0/24`) no se para ni se modifica. No se reconstruye la VPN ni se cambian las LAN `10.10.10.0/24` y `10.20.20.0/24` ni la gestión `172.20.22.0/24`.

## Hecho en el árbol

1. Auditoría de la topología en marcha, escrita en `docs/AUDITORIA_INICIAL.md`. La VPN estaba sana; no hubo corrección previa.
2. Fragmento `configs/snmp/agente.rsc` copiado dentro de los ocho `configs/*.rsc`. Comunidad `mpls-ro`, solo lectura, origen `172.20.22.0/24`, VRF `mgmt`. SNMPv3 queda documentado en `docs/SNMP.md` y no se implementa.
3. DHCP en `ether3` de los cuatro CE (`configs/dhcp/` y el `.rsc` de cada CE). Concesión 10 minutos. DNS anunciado: el gateway. Reserva de la MAC fija del cliente.
4. `apps/pedidos/` copiado sin cambiar la lógica. `scripts/arranque-cliente.sh` para `pc-a`, `pc-b`, `srv-a` y `srv-b`: udhcpc, sin pisar la default de eth0, ruta de la otra sede, ruta del prefijo externo solo en la sucursal propia, `/32` de `srv-b` y API en los dos servidores.
5. Nodo `inet` (`172.20.22.40`) con `203.0.113.10` y `198.51.100.10`, `ip_forward=0` y un HTTP de prueba. NAT masquerade solo en `ce1` y `ce-b1`, salida `ether4`, origen `10.10.10.0/24`, sin ruta por defecto. El filtro `hacia-pe` no se tocó.
6. `tests/infra/test_fragmentos_rsc.py` comprueba que el texto importado no se separa del fragmento.
7. Scripts: `verificar-prerrequisitos.sh`, `desplegar-mpls-nos.sh`, `simular-falla-pe1-ether3.sh`, `destruir-mpls-nos.sh`. El despliegue de infraestructura, en su primera pasada, detectó `nms/compose.yml` y no lo arrancó. Desde el cierre, `desplegar-mpls-nos.sh` hace `docker compose -f nms/compose.yml up -d --build` y `destruir-mpls-nos.sh` hace el `down` de ese proyecto, sin prune y sin tocar `clab-mpls-empresa-*`.

## Despliegue previsto

1. `docker compose -f observabilidad/compose.yml down` (proyecto `mpls-nos-observabilidad`).
2. `containerlab destroy` del `mpls-nos.clab.yml` que hoy posee los contenedores (el del otro árbol), con `--cleanup` de ese laboratorio.
3. `containerlab deploy` desde este repositorio.
4. Esperar `chr-launch: RouterOS ready` en los ocho CHR.
5. Volver a levantar `observabilidad/compose.yml` de este repositorio. La red externa sigue siendo `mpls-nos-mgmt`.

`sudo apt-get install snmp` no se pudo ejecutar: sudo pide contraseña. Las consultas SNMP, si siguen sin cliente en el anfitrión, salen de un contenedor efímero `python:3.12-alpine` con `net-snmp-tools` y `--network host`, para que el origen sea `172.20.22.1`. Ese contenedor se borra al terminar y no sustituye al agente del CHR.

## Pruebas

El detalle y las capturas están en `docs/PRUEBAS_INFRA.md` y `docs/evidencias/`. Resumen de lo que sí se ejecutó el 2026-12-07:

- [x] `tests/infra/test_fragmentos_rsc.py`: 5 pruebas, todas OK.
- [x] `snmpget` de `sysName` en los ocho CHR, origen `172.20.22.1`. La comunidad `public` no obtiene respuesta.
- [x] `ifName` de PE1: `ether3` es el ifIndex 4. `ifHCInOctets` responde `Counter64`.
- [x] Baja de pe1 ether3: admin y oper en `INTEGER: 2`. Restauración por trap. El primer ping perdió 1 de 3; el siguiente, con OSPF otra vez en `Full`, fue 3/3.
- [x] DHCP en los cuatro clientes, con la IP reservada, máscara, gateway y DNS del gateway. DORA y renovación por `SIGUSR1` capturados en pc-a. No se esperó el T1 de 300 s.
- [x] NAT de A y de B: la LAN ve el origen real, inet ve la dirección del CE, el contador de la regla sube con el HTTP y no con el ping MPLS. `pc-a` no abre `198.51.100.10`. `10.202.20.10` no responde desde A y sí desde B.
- [x] Grafana `127.0.0.1:3001` con `database: ok`. `mpls-empresa` siguió en 12 contenedores.

`sudo apt-get install snmp` pidió contraseña y no se instaló. El cliente Net-SNMP corrió en un contenedor efímero con `--network host` y se borró. `nms/compose.yml` apareció durante el deploy de infraestructura; esa pasada no lo arrancó.

## Cierre del NMS — 2026-12-07

Los CHR ya estaban sanos, con la etiqueta de topología de este árbol. No se volvió a ejecutar `containerlab deploy`. Solo se construyó y arrancó `nms/compose.yml`. El contenedor quedó en `127.0.0.1:8050`, unido a `mpls-nos-mgmt` (`172.20.22.3` en la prueba), sin montar `docker.sock`. Grafana siguió en `127.0.0.1:3001`.

El primer proceso falló porque el YAML real declara extremos como mapa (`node` / `interface`) y el inventario solo partía `nodo:interfaz`. Se aceptaron las dos formas. `pytest` dentro de la imagen: 36 passed. El detalle de HTTP, del sondeo y del incidente está en `docs/PRUEBAS_NMS.md`.

`ESPERA_CAIDA` (por defecto 0) alarga la ventana con `pe1 ether3` apagada. Con `ESPERA_CAIDA=35` el incidente 1 se abrió (`admin_down`, enlace `p:ether2--pe1:ether3`, 23:58:02Z) y se cerró (23:58:37Z, 35 s). Los avisos quedaron en modo prueba, `entregado=0`. `ether3` volvió a `UP`.

Documentación: `README.md`, `docs/MANUAL_USUARIO.md`, `docs/MANUAL_TECNICO.md`, `docs/GLOSARIO.md`, `docs/GUIA_EJECUCION_Y_PRUEBAS.md`, `docs/MATRIZ_PRUEBAS.md`, `docs/REPORTE_PROYECTO.md`. No hay `pandoc` ni `weasyprint`; no se generó PDF.

### Sigue pendiente

- Meta es el proveedor principal de WhatsApp (`WHATSAPP_PROVIDER=meta`). CallMeBot queda alternativo porque llegó al límite diario y no respalda a Meta. Falta pegar `META_ACCESS_TOKEN` en `nms/.env`, recrear solo el NMS y lanzar una vez `docker compose -f nms/compose.yml exec nms python probar_whatsapp.py`. Sin HTTP 200 y `wamid` no se repite la caída de `pe1 ether3`.
- Twilio sigue en el código y solo entra con `WHATSAPP_PROVIDER=twilio`.
- Renovación DHCP espontánea al T1 de 300 s. La captura existente es Request/ACK por `SIGUSR1`.
- Paquete `snmp` del anfitrión (`sudo` pide contraseña).
- Mapa de Grafana sin `inet` (OBS-01). El health sí respondió.
- PDF del reporte.

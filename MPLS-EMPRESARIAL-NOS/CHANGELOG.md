# Changelog

## 2026-12-07

- Auditoría del laboratorio vivo `mpls-nos` (OSPF, LDP, VPNv4, VRF, ping intraempresa, aislamiento de `10.202.20.10` y Grafana en el puerto 3001). Quedó en `docs/AUDITORIA_INICIAL.md`. La VPN no requirió reparación.
- SNMP de solo lectura en los ocho CHR, restringido a `172.20.22.0/24` y a la VRF `mgmt`. SNMPv3 se documenta como recomendación y no se configura.
- DHCP en ether3 de los cuatro CE, con reserva de MAC, y arranque de clientes por udhcpc sin sustituir la ruta de gestión.
- Nodo `inet` y NAT de sucursal en ce1 y ce-b1. El filtro BGP hacia el PE no se modifica.
- Scripts para comprobar prerrequisitos, desplegar, simular la caída de pe1 ether3 y destruir solo `mpls-nos`.

- Laboratorio `mpls-nos` redesplegado desde este árbol. Los ocho CHR importaron el `.rsc`. Observabilidad de nuevo en `127.0.0.1:3001`. `mpls-empresa` no se tocó.
- Pruebas reales en `docs/PRUEBAS_INFRA.md`: SNMP en los ocho, ifIndex 4 para ether3 de PE1, `ifHCInOctets` en Counter64, baja y restauración de esa interfaz, DHCP con DORA y renovación por SIGUSR1, y NAT de A y de B con captura a ambos lados del CE. El ping MPLS no incrementa el contador de la regla NAT.

- El despliegue arranca el NMS (`nms/compose.yml`, `127.0.0.1:8050`, red `mpls-nos-mgmt`, sin `docker.sock`). La destrucción baja ese proyecto sin prune y sin tocar `clab-mpls-empresa-*`. `ESPERA_CAIDA` alarga la ventana de `scripts/simular-falla-pe1-ether3.sh`; el valor por defecto sigue en 0 y el trap restaura `ether3`.
- El inventario acepta extremos de enlace en forma de mapa (`node` / `interface`), que es como el YAML fija la MAC. El primer arranque contra el laboratorio fallaba por eso. Tras reconstruir la imagen, `pytest` dentro del contenedor dio 36 passed.
- Prueba del NMS contra el laboratorio ya sano, sin redesplegar los CHR, en `docs/PRUEBAS_NMS.md`. HTTP 200. Sondeo real de los ocho CHR. `pe1 ether3` en UP (ifIndex 4) antes de la falla. Con `ESPERA_CAIDA=35` el incidente 1 se abrió a las 23:58:02Z y se cerró a las 23:58:37Z (35 s, modo prueba, `entregado=0`). `ether3` quedó UP. Grafana siguió en el puerto 3001.
- Documentación: README, manual de usuario, manual técnico, glosario, guía de ejecución, matriz y reporte. El reporte no se exportó a PDF: en el anfitrión no hay `pandoc` ni `weasyprint`.

Sigue pendiente: credenciales Twilio (WAP-01 y WAP-02; el envío real no se ejecutó), la renovación DHCP espontánea al T1 de 300 s, el paquete `snmp` del anfitrión y el mapa de Grafana, que no incluye `inet`.

## 2026-12-08

- Notificador de Telegram por la Bot API oficial (`urllib`), con prioridad sobre Twilio si `TELEGRAM_ENABLED=true` y hay token y chat id. Twilio no se quita. En este entorno el sandbox de Twilio y CallMeBot no contestaron; el envío real por Telegram queda pendiente de que el usuario ponga el token y el chat id. WAP-01 sigue pendiente.
- El canal obligatorio pasa a ser WhatsApp por la API oficial de Meta (Graph, texto libre con `urllib`). Twilio y CallMeBot no contestaron. Telegram queda en el código solo como respaldo. Sin token de Meta no se llama a Graph y el modo prueba no marca entregado. WAP-01 no se marca como enviado: sigue pendiente.
- El canal de la entrega pasa a WhatsApp por CallMeBot (`urllib`, sin dependencia nueva). CallMeBot sí respondió. Faltan `CALLMEBOT_APIKEY` y `CALLMEBOT_PHONE` en `nms/.env`. WAP-01 no se marca como enviado: sigue pendiente.
- CallMeBot alcanzó el límite diario. El proveedor principal pasa a ser Meta WhatsApp Cloud API (`WHATSAPP_PROVIDER=meta`), sin SDK nuevo y sin respaldo automático a CallMeBot ni a Twilio. Un HTTP 200 con `wamid` queda como solicitud aceptada, no como entrega al teléfono. El comando de un solo mensaje de prueba es `python probar_whatsapp.py`. En esta pasada `META_ACCESS_TOKEN` no estaba en `nms/.env`: no se llamó a Graph y no se bajó `pe1 ether3`. El sondeo SNMP siguió.

# Sistema de gestión sobre la L3VPN MPLS del laboratorio mpls-nos

**Asignatura:** Administración de Servicios en Red

**Profesor:** Fabian Gaspar Medina

**Institución:** Instituto Politécnico Nacional — ESCOM

**Fecha:** 8 de diciembre de 2026

**Integrantes**

| Nombre | Boleta | Correo | Firma |
| --- | --- | --- | --- |
| Oliver Jesus Olvera Olvera | 2022630609 | (pendiente) | |

**Laboratorio:** `mpls-nos`, MikroTik CHR 7.24.5, gestión `172.20.22.0/24`.

**Repositorio de trabajo:** `/home/oliverx25/MPLS-NETWORK-MANAGEMENT/MPLS-EMPRESARIAL-NOS`.

---

## Índice

1. Introducción
2. Problema
3. Objetivos
4. Marco teórico
5. Justificación
6. Arquitectura
7. Topología real
8. Metodología
9. Implementación
10. Explicación del código
11. Configuración
12. Pruebas reales
13. Evidencias
14. Resultados
15. Limitaciones
16. Conclusiones
17. Referencias
18. Anexos

---

## 1. Introducción

La materia pide una topología de GNS3. El profesor autorizó Containerlab en su lugar. Este laboratorio se llama `mpls-nos` y la interfaz dibuja esa topología, no un archivo de GNS3.

El laboratorio ya ofrecía una VPN de capa 3 sobre MPLS con ocho routers MikroTik CHR y cuatro clientes. Dos empresas usan las mismas direcciones de LAN y quedan separadas por VRF. Este trabajo añade, sobre esa VPN y sin reconstruirla, tres piezas: un agente SNMP de solo lectura en cada CHR, direcciones de LAN entregadas por DHCP y una traducción de direcciones hacia un nodo de prueba llamado `inet`. Encima del agente corre un NMS en Python que consulta esos routers, dibuja la topología y registra incidentes.

El laboratorio paralelo de FRRouting (`mpls-empresa`, gestión `172.20.21.0/24`) permaneció encendido. Las medidas de este reporte salen de `mpls-nos`.

## 2. Problema

Quien opera la VPN veía el tablero de Grafana, alimentado por la API REST de RouterOS, y no tenía un sondeo SNMP propio ni un registro de incidentes ligado al estado de las interfaces. Las direcciones de los clientes estaban fijas en el arranque, así que no había un intercambio DHCP que mostrar. Tampoco había un destino externo a la VPN donde comprobar que la traducción de una sucursal no se anuncia al núcleo.

Hacía falta un proceso que leyera el agente estándar de los CHR, distinguiera un enlace apagado por el administrador de un router que no responde, y guardara el incidente aunque el aviso por mensajería no salga.

## 3. Objetivos

- Dejar SNMP v2c de solo lectura en los ocho CHR, aceptando consultas solo desde la red de gestión.
- Entregar por DHCP, con reserva de MAC, las mismas direcciones que ya usaban la VPN y Grafana, sin pisar la ruta de gestión de Docker.
- Traducir en el CE de cada sucursal únicamente el tráfico que sale hacia `inet`, y comprobar que el tráfico de la VPN no incrementa ese contador.
- Construir un NMS que tome el inventario del YAML de Containerlab, sondee en segundo plano, dibuje la topología y abra y cierre incidentes en SQLite.
- Documentar con los comandos y las salidas que sí se ejecutaron, y dejar explícito lo que no se pudo hacer.

## 4. Marco teórico

Una L3VPN separa las tablas de rutas de cada cliente. En este laboratorio la empresa A vive en la VRF `CUST` (RD `65000:1`, RT `65000:100`) y la empresa B en `CUST_B` (RD `65000:201` en PE1 y `65000:202` en PE2, RT `65000:200`). El núcleo aprende las loopbacks con OSPF y las etiquetas de transporte con LDP. Entre los PE hay MP-BGP de la familia VPNv4. El recorrido de un pedido y el significado de cada sigla de ese camino están en `GLOSARIO_Y_EXPLICACION.md`.

SNMP versión 2c identifica al lector con una comunidad que viaja en claro. El agente de RouterOS 7.24.5 ya implementa IF-MIB y SNMPv2-MIB. `ifIndex` es un índice del agente, no el número que aparece en el nombre `ether3`. `ifAdminStatus` e `ifOperStatus` valen 1 cuando la interfaz está arriba y 2 cuando está abajo. `ifHCInOctets` es un contador de 64 bits. En una red de producción la recomendación es SNMPv3 con autenticación y cifrado (`authPriv`); este laboratorio no lo configura y lo deja escrito en `docs/SNMP.md`.

DHCP (RFC 2131) obtiene una dirección con Discover, Offer, Request y ACK. A la mitad del tiempo de concesión el cliente intenta renovar (T1) con un Request unicast, sin repetir el Discover. NAT de origen, en la forma masquerade de RouterOS, sustituye la dirección de origen de los paquetes que salen por una interfaz concreta. Si la regla exige esa interfaz de salida, el tráfico que entra a la VPN por otra interfaz no coincide y no se traduce.

## 5. Justificación

Instalar Net-SNMP dentro del CHR obligaría a sustituir la imagen. El agente que ya trae RouterOS basta, y el NMS habla con él mediante PySNMP. Un `dnsmasq` aparte quedaría fuera del gateway que ya es el CE. La traducción se hace con `/ip firewall nat` porque dentro de RouterOS no hay nftables, y el filtro BGP `hacia-pe` ya rechaza lo que no es la LAN del cliente, así que el prefijo hacia `inet` no entra en la VPN.

El sondeo vive en un hilo y la interfaz solo lee la última muestra. Así un navegador lento no retrasa la detección. El incidente se confirma con varias muestras seguidas para no avisar por un único timeout. El aviso de WhatsApp está en otro módulo. El proveedor principal es la Cloud API de Meta. Si faltan sus credenciales, la fila del incidente sigue existiendo y el sondeo no se detiene.

## 6. Arquitectura

```text
Navegador  --  127.0.0.1:8050  --  Dash
                                    |
                                    lee la última muestra
                                    |
Sondeo (hilo, cada 5 s)  --  PySNMP UDP/161  --  8 CHR en 172.20.22.0/24
        |
        +-- SQLite (incidentes y avisos)
        |
        +-- notificador (Meta si WHATSAPP_PROVIDER=meta; si no, el orden anterior)

pc / srv  -- DHCP en ether3 del CE --  LAN 10.10.10.0/24 o 10.20.20.0/24
ce1 / ce-b1  -- NAT solo por ether4 --  inet (203.0.113.10 y 198.51.100.10)
ce  -- sin NAT --  PE  --  núcleo MPLS  --  la otra sede
```

Grafana permanece en `127.0.0.1:3001`, alimentado por su colector REST. El NMS no monta el socket de Docker y no lee métricas de ese colector. Se une a la red Docker `mpls-nos-mgmt` para que el origen de SNMP caiga en `172.20.22.0/24`.

## 7. Topología real

Trece nodos en el YAML actual. Ocho CHR `mikrotik/chr:7.24.5`, cuatro clientes `python:3.12-alpine` y `inet` en la misma imagen. Gestión:

| Nodo | Gestión |
| --- | --- |
| pe1, p, pe2, p2 | 172.20.22.11–14 |
| ce1, ce2, ce-b1, ce-b2 | 172.20.22.21–24 |
| pc-a, srv-a, pc-b, srv-b | 172.20.22.31–34 |
| inet | 172.20.22.40 |

`ether1` de cada CHR es la gestión (`eth0` del contenedor) y queda fuera de OSPF, LDP y de las VRF de cliente. Las LAN de datos siguen siendo `10.10.10.0/24` en las sucursales y `10.20.20.0/24` en los centros de datos. `srv-b` conserva `10.202.20.10/32` en loopback. Hacia `inet`, `ce1` usa `203.0.113.1/24` en ether4 e `inet` usa `203.0.113.10/24`. `ce-b1` usa `198.51.100.1/24` e `inet` usa `198.51.100.10/24` en la otra interfaz. `inet` tiene el reenvío IP en 0.

El camino principal de PE1 hacia PE2 es ether3 hacia `p`, costo OSPF 10. Ese es el enlace que la prueba de falla deshabilita.

## 8. Metodología

1. Se auditó el laboratorio vivo sin cambiar routers. El resultado está en `docs/AUDITORIA_INICIAL.md`. La VPN respondía y no hubo reparación previa.
2. Se añadieron los fragmentos SNMP, DHCP y NAT, se copió la aplicación de pedidos y se redesplegó solo `mpls-nos` desde este repositorio. `mpls-empresa` siguió en 12 contenedores.
3. Se midió SNMP, la baja de `pe1 ether3`, DHCP y NAT. Esas salidas están en `docs/PRUEBAS_INFRA.md` y en `docs/evidencias/`.
4. Se arrancó el NMS contra ese laboratorio, ya sano, sin volver a desplegar los CHR. La pasada está en `docs/PRUEBAS_NMS.md`.
5. Lo que no se pudo ejecutar queda en la matriz como pendiente o parcial, con el comando que habría que lanzar.

No se inventan capturas. Donde un archivo pcap solo contiene la cabecera, se dice así.

## 9. Implementación

El agente SNMP se habilita en la VRF `mgmt`. La comunidad `mpls-ro` tiene `read-access` y no tiene `write-access`, y su lista de direcciones es `172.20.22.0/24`. La comunidad `public` se deshabilita. Una regla de input descarta UDP/161 cuyo origen esté fuera de esa subred. RouterOS 7.24.5 no lista un servicio `snmp` en `/ip service`; el fragmento no intenta un `set` que fallaría el import.

DHCP vive en `ether3` de cada CE, concesión 10 minutos, DNS igual al gateway, y una reserva para la MAC que Containerlab fija en el enlace. El arranque del cliente usa `udhcpc`. El hook instala la dirección y no instala una ruta por defecto en `eth1`, de modo que la default del contenedor sigue siendo `172.20.22.1` por `eth0`.

La regla NAT es `srcnat masquerade` con `out-interface=ether4` y `src-address=10.10.10.0/24`. No se añade ruta por defecto en la tabla principal. El filtro `hacia-pe` no se modificó.

El NMS lee el YAML, consulta los ocho CHR, clasifica interfaces y enlaces, y escribe incidentes en SQLite. La interfaz es Dash con Cytoscape, posiciones tomadas de las anotaciones de TopoViewer. El primer arranque contra el YAML real falló: varios enlaces declaran el extremo como mapa (`node`, `interface`, `mac`) y el parser solo aceptaba `nodo:interfaz`. Se aceptaron las dos formas y se reconstruyó la imagen.

## 10. Explicación del código

`cargar_inventario` recorre `topology.nodes` y `topology.links`. `_partir_extremo` distingue un diccionario de una cadena. El identificador del enlace ordena los dos extremos para que el mismo cable tenga una sola clave. La tabla `CATALOGO` asigna rol, empresa y sede; un CHR desconocido admite SNMP y un Linux desconocido no.

`GestorSnmp.consultar` pide `sysDescr`, `sysUpTime` y `sysName`, descubre `ifIndex` por `ifName` y, si hace falta, por `ifDescr`, y lee los contadores de 64 bits. Si el agente no los entrega, el código cae a los de 32 bits y lo marca. En este laboratorio no hizo falta. Si la consulta falla, el nodo queda inalcanzable y sus interfaces no se rellenan como caídas. `poller.py` publica una línea por ciclo con el `sysName` de cada router y, si PE1 respondió, el admin, el oper y el estado de `ether3`. Esa línea no incluye la comunidad.

`clasificar_interfaz` devuelve `ADMIN_DOWN` cuando el admin es 2, antes de mirar el oper. `correlacionar_enlace` elige el peor estado de los dos extremos. `GestorIncidentes` cuenta muestras consecutivas. Con el umbral en 3, la tercera muestra mala abre la fila y la tercera buena la cierra. Hay una clave por enlace. `ether1` y la loopback no se vigilan.

`crear_notificador` elige el canal con `WHATSAPP_PROVIDER`. En este despliegue es `meta`. Si la variable está vacía, se conserva el orden anterior y CallMeBot tiene prioridad cuando hay apikey y teléfono. Meta no se respalda con CallMeBot. Un HTTP 200 con `messages[0].id` guarda el `wamid` y clasifica la solicitud como aceptada; no es entrega al teléfono. `NotificadorWhatsAppTwilio` solo pone `entregado` cuando el estado es `delivered` o `read`. Si faltan las credenciales de Meta, se registra el nombre de la variable y el ciclo SNMP continúa.

`simular-falla-pe1-ether3.sh` deshabilita la interfaz por la API REST y registra un `trap` que la vuelve a habilitar. `ESPERA_CAIDA`, por defecto 0, duerme con la interfaz apagada los segundos que se le pasen, para que el umbral del NMS pueda cumplirse. `desplegar-mpls-nos.sh` termina con `docker compose -f nms/compose.yml up -d --build`. `destruir-mpls-nos.sh` hace el `down` de ese proyecto antes de destruir la topología, rechaza cualquier archivo que no declare `name: mpls-nos` y compara el número de contenedores de `mpls-empresa` antes y después.

## 11. Configuración

Dependencias fijadas en `nms/requirements.txt`: Dash 2.18.2, dash-cytoscape 1.0.2, PySNMP 7.1.35, pyasn1 0.6.5, PyYAML 6.0.4, python-dotenv 1.2.4, twilio 9.14.0 y pytest 9.2.0. La imagen base es `python:3.12-slim`. En la construcción del 2026-12-07 las ruedas se instalaron sin compilador adicional.

Variables con efecto en el laboratorio, y su valor por defecto:

| Variable | Valor |
| --- | --- |
| NMS_INTERVALO | 5 |
| NMS_MUESTRAS_INCIDENTE | 3 |
| NMS_COMUNIDAD_SNMP | mpls-ro |
| NMS_PUERTO | 8050, publicado en 127.0.0.1 |
| NMS_GRAFANA_URL | http://127.0.0.1:3001 |
| WHATSAPP_ENABLED | true en este despliegue; si no es `true`, no se envía |
| WHATSAPP_PROVIDER | `meta`. Vacío conserva la prioridad anterior de CallMeBot |
| META_API_VERSION | `v25.0` en `.env`; si falta, el código usa `v21.0` |
| META_PHONE_NUMBER_ID, META_WABA_ID, META_WHATSAPP_TO | En `nms/.env`. No se repiten aquí |
| META_ACCESS_TOKEN | Token temporal de la app. No está en el repositorio y caduca |

`nms/.env` no se versiona. El ejemplo está en `nms/.env.example`.

El contenedor del NMS, en la prueba, obtuvo `172.20.22.3` en `mpls-nos-mgmt`. Esa dirección está dentro del prefijo que la comunidad acepta.

## 12. Pruebas reales

La auditoría previa, con direcciones estáticas, midió OSPF en `Full` en el núcleo, vecinos LDP operativos, las sesiones eBGP de las cuatro sedes y la VPNv4 entre PE1 y PE2. `pc-a` llegó a `10.20.20.10` (2/2, ttl 60) y no obtuvo respuesta de `10.202.20.10`. `pc-b` llegó a los dos destinos. Grafana en el puerto 3001 respondió `database: ok`, versión 11.6.3.

Después del redespliegue:

- `sysName` correcto en los ocho routers. La comunidad `public` no obtuvo respuesta de PE1.
- `ether3` de PE1 es el ifIndex 4. `ifHCInOctets` respondió Counter64.
- Al deshabilitar `pe1 ether3`, admin y oper fueron `INTEGER: 2`. Se restauró por el `trap`. El primer ping perdió 1 de 3. El siguiente, con la vecindad OSPF otra vez en `Full`, fue 3/3, ttl 60, rtt 3.5–6.2 ms.
- Los cuatro clientes recibieron la IP reservada, máscara `255.255.255.0`, gateway y DNS del gateway, concesión 600 s. La ruta default siguió en `eth0`.
- DORA de `pc-a` capturado. La renovación capturada es Request/ACK provocado con `SIGUSR1`, no el T1 espontáneo de 300 s.
- NAT de A: la LAN ve `10.10.10.10` y `inet` ve `203.0.113.1`, secuencia TCP `608110717`, HTTP 200. El contador de ce1 subió a 1 paquete / 60 bytes con `wget` y no se movió con 3 ping a `10.20.20.10`. Ese ICMP no aparece en `inet` (`mpls-sin-nat-inet.pcap`, 24 bytes, solo cabecera). `pc-a` agotó el tiempo contra `198.51.100.10`.
- NAT de B: `inet` ve `198.51.100.1`, secuencia `891815196`, HTTP 200.
- PE1 no tiene esas rutas externas. `inet` tiene `ip_forward=0`.

El NMS, sin redesplegar los CHR:

- `curl` a `http://127.0.0.1:8050/` devolvió `HTTP/1.1 200 OK` (Werkzeug/3.0.6, Python/3.12.16, 4053 bytes).
- `/_dash-layout` devolvió HTTP 200 y 17381 bytes, con los trece nodos, `inet` incluido.
- El registro de sondeo, desde `2026-12-07T23:56:00+00:00`, lista los ocho `sysName` y `pe1.ether3 ifIndex=4 admin=1 oper=1 estado=UP`. El panel de PE1 mostró `RouterOS CHR 7.24.5 (stable)` y `ether3` operativa con contador de 64 bits.
- `ESPERA_CAIDA=35 bash scripts/simular-falla-pe1-ether3.sh` salió con código 0. SNMP volvió a ver `INTEGER: 2`. El ping de esta ejecución fue 3/3, ttl 60 (la pérdida de un paquete es la de la pasada de infraestructura, no esta).
- El incidente 1 se abrió a las `2026-12-07T23:58:02+00:00` (`admin_down`, enlace `p:ether2--pe1:ether3`, interfaz `pe1:ether3`) y se cerró a las `2026-12-07T23:58:37+00:00`, duración 35 s. Los dos avisos quedaron en `modo_prueba`, `entregado=0`, sin SID.
- En la muestra que abrió el incidente, el detalle guardado dice `p:ether2=UP`. El enlace se clasificó `ADMIN_DOWN` por el extremo de PE1.
- `ether3` volvió a `admin=1 oper=1 estado=UP` en la muestra `2026-12-07T23:58:25+00:00` y se mantuvo así.
- `pytest` dentro de la imagen: `36 passed`.
- `scripts/verificar-prerrequisitos.sh`: prerrequisitos listos, 12 contenedores de `mpls-empresa`, aviso de que el anfitrión no tiene `snmpget`.
- Grafana, al terminar, seguía con `database: ok` en el puerto 3001. El NMS seguía healthy en el 8050.

## 13. Evidencias

Archivos en `docs/evidencias/`, tamaños medidos con `ls -l` el 2026-12-07. No hay capturas de pantalla en el repositorio; este reporte no inserta imágenes inventadas.

| Archivo | Bytes | Qué es |
| --- | --- | --- |
| snmp.txt | 5591 | `sysName`, ifName de PE1 y Counter64 |
| falla-ether3.txt | 782 | INTEGER 2 y la restauración de la pasada de infraestructura |
| dora-pc-a.pcap | 1456 | Discover, Offer, Request, ACK |
| renovacion-pc-a.pcap | 740 | Request/ACK por SIGUSR1 |
| nat-lan-pc-a.pcap | 978 | HTTP en la LAN de A |
| nat-inet-eth1.pcap | 978 | El mismo flujo, origen `203.0.113.1` |
| nat-lan-pc-b.pcap | 775 | HTTP en la LAN de B |
| nat-inet-eth2.pcap | 775 | El mismo flujo, origen `198.51.100.1` |
| mpls-sin-nat-pc-a.pcap | 708 | ICMP de la VPN en la LAN, origen sin traducir |
| mpls-sin-nat-inet.pcap | 24 | Solo cabecera pcap; ese ICMP no salió por ether4 |
| conectividad-nat.txt | 4814 | Notas de la pasada de NAT |
| capturas.txt | 98 | Índice breve de capturas |
| despliegue.log | 14301 | Registro del deploy de Containerlab |

La base `nms/datos/nms.sqlite` no se versiona. En el momento de la prueba contenía el incidente 1 en estado `recuperado` y dos filas en `avisos`.

## 14. Resultados

El agente de los ocho CHR responde a la comunidad de laboratorio y no responde a `public`. El NMS, desde `172.20.22.3`, lee esos agentes, muestra la topología del YAML (con `inet`) y abrió y cerró un incidente de `pe1 ether3` cuando el script la deshabilitó y la restauró. DHCP entregó las cuatro reservas y la API de pedidos respondió la empresa correcta. NAT tradujo el HTTP de cada sucursal y no tradujo el ping de la VPN. El 7 de diciembre el aviso del incidente 1 quedó en modo prueba. El 8 de diciembre, con CallMeBot activo, se repitió la baja de `pe1 ether3`. SNMP volvió a ver admin y oper en `INTEGER: 2` (ifIndex 4). El incidente 2 se abrió a las 20:49:52Z y se cerró a las 20:50:37Z, 45 s. Los dos avisos, detección y recuperación, quedaron `entregado=1`. El ping de la empresa A, ya restaurado el enlace, fue 3/3.

`sudo apt-get install snmp` no instaló el paquete. Las consultas de aceptación usaron Net-SNMP 5.9.5.2 dentro de un contenedor con la red del anfitrión.

## 15. Limitaciones

- SNMPv3, traps y SNMP SET no están implementados.
- CallMeBot entregó el incidente 2 y después alcanzó el límite diario. El proveedor principal pasó a ser Meta WhatsApp Cloud API. No hay plantillas ni webhook: el texto libre solo sale en la ventana de 24 horas, y un HTTP 200 con `wamid` no demuestra que el teléfono lo mostró. El token temporal caduca. En la pasada de esta migración `META_ACCESS_TOKEN` no estaba en `nms/.env`, así que no se llamó a Graph y no se repitió la baja de `pe1 ether3`. El token no está en este reporte.
- La renovación DHCP capturada se forzó con `SIGUSR1`. El T1 espontáneo de 300 s no se esperó.
- El paquete `snmp` del anfitrión no está instalado, porque `sudo` pide contraseña.
- El mapa de Grafana no incluye `inet`: no se regeneró. El health de Grafana sí respondió (OBS-01, parcial).
- El PDF se genera aparte, a partir de este Markdown. El anexo de código que sigue es el que estaba en el archivo al redactarlo; el código vigente del aviso está en `nms/notifier.py`.
- Al abrir el incidente de prueba, el extremo remoto `p:ether2` seguía en `UP` en esa muestra. La clasificación del enlace usó `ADMIN_DOWN` de PE1. No se dejó `ether3` apagada.
- La interfaz se comprobó por HTTP, por `/_dash-layout`, por el callback del panel y, ya con el incidente cerrado, abriendo `http://127.0.0.1:8050/` en el navegador. A las `2026-12-08T00:05:30+00:00` la barra decía operativo, 8 de 8 routers disponibles, 15 enlaces activos y 0 incidentes abiertos. La tabla mostraba el incidente 1 recuperado y el aviso en modo prueba. El mapa, dibujado en un canvas, incluye `inet`. No se hizo clic sobre un nodo en esa vista.

## 16. Conclusiones

La L3VPN que ya estaba desplegada admite un sondeo SNMP de solo lectura sin cambiar las LAN ni la gestión, y sin tocar el laboratorio FRR. DHCP con reserva conserva las direcciones que la aplicación y Grafana esperan, y el DORA queda capturado. La traducción de la sucursal se queda en el CE: el contador de la regla se mueve con el HTTP hacia `inet` y no con el ping que cruza la VPN.

El NMS distingue el inventario declarado del estado medido, confirma la falla con tres muestras y guarda el incidente aunque el mensajero esté en modo prueba o Meta rechace el aviso. Eso se observó el 2026-12-07 con `pe1 ether3`: el incidente 1 duró 35 s y `ether3` volvió a operar. El 8 de diciembre el incidente 2 repitió esa baja con CallMeBot: los dos avisos quedaron entregados y el enlace volvió. CallMeBot llegó a su límite diario y el canal principal pasó a la Cloud API de Meta. Siguen pendientes el token temporal en `nms/.env`, la confirmación en el teléfono, la renovación DHCP al T1 de cinco minutos y el paquete `snmp` del anfitrión. El detalle está en `docs/MATRIZ_PRUEBAS.md`.

## 17. Referencias

1. J. Case, K. McCloghrie, M. Rose y S. Waldbusser, «Management Information Base for Version 2 of the Simple Network Management Protocol (SNMPv2)», RFC 1907, 1996.
2. K. McCloghrie y F. Kastenholz, «The Interfaces Group MIB», RFC 2863, 2000.
3. R. Droms, «Dynamic Host Configuration Protocol», RFC 2131, 1997.
4. P. Srisuresh y K. Egevang, «Traditional IP Network Address Translator», RFC 3022, 2001.
5. MikroTik, documentación de RouterOS 7, secciones SNMP, DHCP Server e IP Firewall NAT. Consultada sobre la versión de imagen 7.24.5.
6. Meta, WhatsApp Cloud API, guía de inicio. <https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started>. El código usa mensajes `type=text` dentro de la ventana de 24 horas. Twilio permanece como alternativa y su sandbox no es el canal de este despliegue.
7. Containerlab, documentación de la topología y de los extremos con MAC (`type: veth`). Versión usada: 0.83.0.
8. Plotly, Dash 2.18 y dash-cytoscape 1.0.2. PySNMP 7.1.35.

## 18. Anexos

El anexo A es el código del NMS que está en `nms/` (módulos de la aplicación, Dockerfile, compose, requisitos y el ejemplo de entorno). No se pegan bibliotecas de terceros ni el archivo `.env`. El anexo B son los fragmentos `.rsc` nuevos: SNMP, DHCP y NAT. Los `.rsc` completos que Containerlab importa viven en `configs/` y contienen, además, la VPN que ya existía; el test de fragmentos comprueba que estos bloques siguen dentro.

El código se copia tal como está en el árbol el 2026-12-07, después del arreglo del extremo en forma de mapa y de la línea de registro del sondeo.

## Anexo A. Código del NMS

### Módulos, imagen y compose

#### `nms/config.py`

```python
"""Configuración del NMS leída del entorno.

Los valores por defecto corresponden al laboratorio mpls-nos.
python-dotenv carga ``nms/.env`` si existe, sin pisar variables ya definidas.
Este módulo no imprime comunidades ni tokens.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

CARPETA_NMS = Path(__file__).resolve().parent
CARPETA_REPO = CARPETA_NMS.parent


def _texto(entorno: dict[str, str], clave: str, defecto: str) -> str:
    bruto = entorno.get(clave)
    if bruto is None or str(bruto).strip() == "":
        return defecto
    return str(bruto).strip()


def _entero(entorno: dict[str, str], clave: str, defecto: int) -> int:
    bruto = entorno.get(clave)
    if bruto is None or str(bruto).strip() == "":
        return defecto
    return int(str(bruto).strip())


def _decimal(entorno: dict[str, str], clave: str, defecto: float) -> float:
    bruto = entorno.get(clave)
    if bruto is None or str(bruto).strip() == "":
        return defecto
    return float(str(bruto).strip())


def _ruta(valor: str) -> Path:
    ruta = Path(valor)
    if not ruta.is_absolute():
        ruta = (CARPETA_NMS / ruta).resolve()
    return ruta


@dataclass(frozen=True)
class Configuracion:
    intervalo: float
    concurrencia: int
    timeout_snmp: float
    reintentos_snmp: int
    muestras_incidente: int
    puerto: int
    host: str
    comunidad_snmp: str
    puerto_snmp: int
    url_grafana: str
    whatsapp_habilitado: bool
    twilio_sid: str
    twilio_token: str
    twilio_desde: str
    twilio_hacia: str
    reintentos_aviso: int
    cache_indices_segundos: float
    ruta_topologia: Path
    ruta_anotaciones: Path
    ruta_despliegue: Path | None
    ruta_sqlite: Path

    def credenciales_completas(self) -> bool:
        return all((self.twilio_sid, self.twilio_token, self.twilio_desde, self.twilio_hacia))

    def texto_publico(self) -> str:
        """Resumen sin comunidad SNMP ni credenciales de Twilio."""
        aviso = "si" if self.whatsapp_habilitado else "no"
        return (
            f"intervalo={self.intervalo}s concurrencia={self.concurrencia} "
            f"host={self.host} puerto={self.puerto} whatsapp={aviso} "
            f"grafana={self.url_grafana}"
        )

    def __repr__(self) -> str:
        return f"Configuracion({self.texto_publico()})"


def cargar_configuracion(entorno: dict[str, str] | None = None) -> Configuracion:
    if entorno is None:
        load_dotenv(CARPETA_NMS / ".env", override=False)
        entorno = dict(os.environ)

    despliegue = _texto(entorno, "NMS_TOPOLOGY_DATA", "")
    whatsapp = _texto(entorno, "WHATSAPP_ENABLED", "false").lower() == "true"
    return Configuracion(
        intervalo=_decimal(entorno, "NMS_INTERVALO", 5),
        concurrencia=_entero(entorno, "NMS_CONCURRENCIA", 8),
        timeout_snmp=_decimal(entorno, "NMS_SNMP_TIMEOUT", 2),
        reintentos_snmp=_entero(entorno, "NMS_SNMP_REINTENTOS", 1),
        muestras_incidente=max(1, _entero(entorno, "NMS_MUESTRAS_INCIDENTE", 3)),
        puerto=_entero(entorno, "NMS_PUERTO", 8050),
        host=_texto(entorno, "NMS_HOST", "0.0.0.0"),
        comunidad_snmp=_texto(entorno, "NMS_COMUNIDAD_SNMP", "mpls-ro"),
        puerto_snmp=_entero(entorno, "NMS_SNMP_PUERTO", 161),
        url_grafana=_texto(entorno, "NMS_GRAFANA_URL", "http://127.0.0.1:3001"),
        whatsapp_habilitado=whatsapp,
        twilio_sid=_texto(entorno, "TWILIO_ACCOUNT_SID", ""),
        twilio_token=_texto(entorno, "TWILIO_AUTH_TOKEN", ""),
        twilio_desde=_texto(entorno, "TWILIO_WHATSAPP_FROM", ""),
        twilio_hacia=_texto(entorno, "TWILIO_WHATSAPP_TO", ""),
        reintentos_aviso=max(1, _entero(entorno, "NMS_NOTIFICACION_REINTENTOS", 2)),
        cache_indices_segundos=_decimal(entorno, "NMS_CACHE_INDICES", 60),
        ruta_topologia=_ruta(_texto(entorno, "NMS_TOPOLOGIA", str(CARPETA_REPO / "mpls-nos.clab.yml"))),
        ruta_anotaciones=_ruta(
            _texto(entorno, "NMS_ANOTACIONES", str(CARPETA_REPO / "mpls-nos.clab.yml.annotations.json"))
        ),
        ruta_despliegue=_ruta(despliegue) if despliegue else None,
        ruta_sqlite=_ruta(_texto(entorno, "NMS_SQLITE", "datos/nms.sqlite")),
    )
```

#### `nms/inventory.py`

```python
"""Inventario leído de mpls-nos.clab.yml.

El YAML es la única fuente de nodos, enlaces, interfaces e IP de gestión.
``topology-data.json`` solo distingue declarado de desplegado; sus enlaces
no se copian. Rol, empresa y sede salen de una tabla por nombre de nodo
porque las etiquetas de Containerlab no traen la empresa.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Ficha:
    rol: str
    empresa: str | None
    sede: str | None
    snmp: bool


# Tabla pequeña. Un nodo que mañana aparezca en el YAML se parsea igual;
# si no está aquí queda como desconocido y, si es CHR, con SNMP.
CATALOGO: dict[str, Ficha] = {
    "pe1": Ficha("PE", "ISP", None, True),
    "pe2": Ficha("PE", "ISP", None, True),
    "p": Ficha("P", "ISP", None, True),
    "p2": Ficha("P", "ISP", None, True),
    "ce1": Ficha("CE", "A", "sucursal", True),
    "ce2": Ficha("CE", "A", "centro de datos", True),
    "ce-b1": Ficha("CE", "B", "sucursal", True),
    "ce-b2": Ficha("CE", "B", "centro de datos", True),
    "pc-a": Ficha("cliente", "A", "sucursal", False),
    "srv-a": Ficha("cliente", "A", "centro de datos", False),
    "pc-b": Ficha("cliente", "B", "sucursal", False),
    "srv-b": Ficha("cliente", "B", "centro de datos", False),
    "inet": Ficha("externo", None, None, False),
}


@dataclass(frozen=True)
class Extremo:
    nodo: str
    interfaz: str


@dataclass(frozen=True)
class Nodo:
    nombre: str
    kind: str
    imagen: str | None
    direccion_gestion: str | None
    rol: str
    empresa: str | None
    sede: str | None
    admite_snmp: bool
    desplegado: bool | None


@dataclass(frozen=True)
class Enlace:
    identificador: str
    extremo_a: Extremo
    extremo_b: Extremo


@dataclass(frozen=True)
class Inventario:
    nombre: str
    nodos: dict[str, Nodo]
    enlaces: list[Enlace]
    solo_desplegados: tuple[str, ...]

    def nodos_snmp(self) -> list[Nodo]:
        return [nodo for nodo in self.nodos.values() if nodo.admite_snmp]

    def interfaces_de(self, nombre: str) -> list[str]:
        encontradas: list[str] = []
        for enlace in self.enlaces:
            for extremo in (enlace.extremo_a, enlace.extremo_b):
                if extremo.nodo == nombre and extremo.interfaz not in encontradas:
                    encontradas.append(extremo.interfaz)
        return encontradas


def identificador_enlace(extremo_a: Extremo, extremo_b: Extremo) -> str:
    par = sorted(((extremo_a.nodo, extremo_a.interfaz), (extremo_b.nodo, extremo_b.interfaz)))
    return f"{par[0][0]}:{par[0][1]}--{par[1][0]}:{par[1][1]}"


def _partir_extremo(valor: object) -> Extremo:
    """Acepta ``nodo:interfaz`` o el mapa ``node``/``interface`` de Containerlab.

    El YAML vivo usa el mapa cuando el enlace fija la MAC (``type: veth``).
    """
    if isinstance(valor, dict):
        nodo = str(valor.get("node") or "").strip()
        interfaz = str(valor.get("interface") or "").strip()
        if not nodo or not interfaz:
            raise ValueError(f"Extremo incompleto: {valor}")
        return Extremo(nodo, interfaz)
    texto = str(valor)
    if ":" not in texto:
        raise ValueError(f"Extremo sin interfaz: {texto}")
    nodo, interfaz = texto.split(":", 1)
    nodo = nodo.strip()
    interfaz = interfaz.strip()
    if not nodo or not interfaz:
        raise ValueError(f"Extremo incompleto: {texto}")
    return Extremo(nodo, interfaz)


def _direccion(valor: object) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    return texto.split("/", 1)[0]


def _admite_snmp(nombre: str, kind: str, ficha: Ficha | None) -> bool:
    if ficha is not None:
        return ficha.snmp
    if kind == "mikrotik_chr":
        return True
    return False


def _nombres_desplegados(ruta: Path | None) -> set[str] | None:
    if ruta is None:
        return None
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    nodos = datos.get("nodes") or {}
    if isinstance(nodos, dict):
        return set(nodos)
    if isinstance(nodos, list):
        return {str(item.get("name") or item.get("id")) for item in nodos if isinstance(item, dict)}
    return set()


def cargar_inventario(ruta_topologia: Path | str, ruta_despliegue: Path | str | None = None) -> Inventario:
    ruta = Path(ruta_topologia)
    documento = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
    topologia = documento.get("topology") or {}
    kinds = topologia.get("kinds") or {}
    crudos = topologia.get("nodes") or {}
    if not isinstance(crudos, dict):
        raise ValueError("topology.nodes no es un mapa")

    despliegue = _nombres_desplegados(Path(ruta_despliegue) if ruta_despliegue else None)
    nodos: dict[str, Nodo] = {}
    for nombre, spec in crudos.items():
        spec = spec or {}
        kind = str(spec.get("kind") or "")
        imagen = spec.get("image")
        if not imagen and kind in kinds:
            imagen = (kinds.get(kind) or {}).get("image")
        ficha = CATALOGO.get(str(nombre))
        if despliegue is None:
            desplegado = None
        else:
            desplegado = str(nombre) in despliegue
        nodos[str(nombre)] = Nodo(
            nombre=str(nombre),
            kind=kind,
            imagen=str(imagen) if imagen else None,
            direccion_gestion=_direccion(spec.get("mgmt-ipv4")),
            rol=ficha.rol if ficha else "desconocido",
            empresa=ficha.empresa if ficha else None,
            sede=ficha.sede if ficha else None,
            admite_snmp=_admite_snmp(str(nombre), kind, ficha),
            desplegado=desplegado,
        )

    enlaces: list[Enlace] = []
    for crudo in topologia.get("links") or []:
        extremos = (crudo or {}).get("endpoints")
        if not isinstance(extremos, (list, tuple)) or len(extremos) != 2:
            raise ValueError(f"Enlace con extremos inesperados: {crudo!r}")
        extremo_a = _partir_extremo(extremos[0])
        extremo_b = _partir_extremo(extremos[1])
        for extremo in (extremo_a, extremo_b):
            if extremo.nodo not in nodos:
                raise ValueError(f"El enlace menciona el nodo desconocido {extremo.nodo}")
        enlaces.append(
            Enlace(
                identificador=identificador_enlace(extremo_a, extremo_b),
                extremo_a=extremo_a,
                extremo_b=extremo_b,
            )
        )

    solo = tuple(sorted(despliegue - set(nodos))) if despliegue is not None else ()
    return Inventario(
        nombre=str(documento.get("name") or ruta.stem),
        nodos=nodos,
        enlaces=enlaces,
        solo_desplegados=solo,
    )
```

#### `nms/topology.py`

```python
"""Posiciones fijas a partir de las anotaciones de TopoViewer.

dash-cytoscape 1.0.2 embebe cytoscape.js 3. Su layout ``preset`` asigna
``position()`` absoluta y se salta los padres; ``relativePosition()`` sí
sumaría el centro del grupo. Con esta versión los hijos conservan la
coordenada de la anotación. ``coordenada_relativa`` resta el centro del
grupo para el caso en que el motor trate la posición del hijo como relativa.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from inventory import Inventario

# Ver el comentario del módulo. No reorganizar: el layout no se vuelve a pedir.
USA_POSICION_RELATIVA = False

COLOR = {
    "UP": "#3ddc97",
    "DOWN": "#ff5c5c",
    "ADMIN_DOWN": "#f08a3a",
    "DEGRADED": "#f5c451",
    "UNKNOWN": "#8b97a8",
    "UNREACHABLE": "#8b97a8",
    "SIN_AGENTE": "#6e7b8b",
}
FORMA = {
    "UP": "ellipse",
    "DOWN": "diamond",
    "ADMIN_DOWN": "rectangle",
    "DEGRADED": "triangle",
    "UNKNOWN": "hexagon",
    "UNREACHABLE": "octagon",
}
LINEA = {
    "UP": "solid",
    "DOWN": "dashed",
    "ADMIN_DOWN": "dashed",
    "DEGRADED": "dotted",
    "UNKNOWN": "dotted",
    "UNREACHABLE": "dotted",
}
MARCA = {
    "UP": "operativo",
    "DOWN": "caído",
    "ADMIN_DOWN": "admin",
    "DEGRADED": "degradado",
    "UNKNOWN": "desconocido",
    "UNREACHABLE": "inalcanzable",
    "SIN_AGENTE": "sin agente",
}
ANCHO = {
    "UP": 2,
    "DOWN": 3,
    "ADMIN_DOWN": 4,
    "DEGRADED": 3,
    "UNKNOWN": 1.5,
    "UNREACHABLE": 2,
}


@dataclass(frozen=True)
class Caja:
    identificador: str
    nombre: str
    x: float
    y: float
    ancho: float
    alto: float
    borde: str
    etiqueta: str


@dataclass(frozen=True)
class Punto:
    x: float
    y: float
    grupo: str | None


@dataclass(frozen=True)
class Anotaciones:
    nodos: dict[str, Punto]
    grupos: dict[str, Caja]


def cargar_anotaciones(ruta: Path | str | None) -> Anotaciones:
    if ruta is None or not Path(ruta).is_file():
        return Anotaciones({}, {})
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    grupos = {}
    for grupo in datos.get("groupStyleAnnotations") or []:
        posicion = grupo.get("position") or {}
        grupos[grupo["id"]] = Caja(
            identificador=grupo["id"],
            nombre=str(grupo.get("name") or grupo["id"]),
            x=float(posicion.get("x", 0)),
            y=float(posicion.get("y", 0)),
            ancho=float(grupo.get("width") or 0),
            alto=float(grupo.get("height") or 0),
            borde=str(grupo.get("borderColor") or "#3d4a5c"),
            etiqueta=str(grupo.get("labelColor") or "#c5d0dc"),
        )
    nodos = {}
    for nodo in datos.get("nodeAnnotations") or []:
        posicion = nodo.get("position") or {}
        nodos[nodo["id"]] = Punto(
            x=float(posicion.get("x", 0)),
            y=float(posicion.get("y", 0)),
            grupo=nodo.get("groupId"),
        )
    return Anotaciones(nodos, grupos)


def centro_grupo(caja: Caja) -> tuple[float, float]:
    if caja.ancho and caja.alto:
        return caja.x + caja.ancho / 2, caja.y + caja.alto / 2
    return caja.x, caja.y


def coordenada_relativa(x: float, y: float, caja: Caja) -> tuple[float, float]:
    cx, cy = centro_grupo(caja)
    return x - cx, y - cy


def _posicion(nombre: str, anotaciones: Anotaciones, reserva: tuple[float, float]) -> tuple[float, float, str | None]:
    punto = anotaciones.nodos.get(nombre)
    if punto is None:
        return reserva[0], reserva[1], None
    if punto.grupo and USA_POSICION_RELATIVA and punto.grupo in anotaciones.grupos:
        relativo = coordenada_relativa(punto.x, punto.y, anotaciones.grupos[punto.grupo])
        return relativo[0], relativo[1], punto.grupo
    return punto.x, punto.y, punto.grupo


def construir_elementos(inventario: Inventario, anotaciones: Anotaciones) -> tuple[list[dict], str]:
    grupos_usados: dict[str, Caja] = {}
    posiciones: dict[str, tuple[float, float, str | None]] = {}
    huerfanos = 0
    for nombre in inventario.nodos:
        punto = anotaciones.nodos.get(nombre)
        if punto is None:
            reserva = (80.0, 780.0 + huerfanos * 70)
            huerfanos += 1
        else:
            reserva = (punto.x, punto.y)
        x, y, grupo = _posicion(nombre, anotaciones, reserva)
        posiciones[nombre] = (x, y, grupo)
        if grupo and grupo in anotaciones.grupos:
            grupos_usados[grupo] = anotaciones.grupos[grupo]
        elif grupo:
            grupos_usados.setdefault(
                grupo,
                Caja(grupo, grupo, 0, 0, 0, 0, "#3d4a5c", "#c5d0dc"),
            )

    elementos: list[dict] = []
    for grupo in grupos_usados.values():
        cx, cy = centro_grupo(grupo)
        elementos.append(
            {
                "data": {
                    "id": grupo.identificador,
                    "label": grupo.nombre,
                    "rol": "grupo",
                },
                "position": {"x": cx, "y": cy},
                "classes": "grupo",
                "selectable": True,
            }
        )
    for nombre, nodo in inventario.nodos.items():
        x, y, grupo = posiciones[nombre]
        datos = {
            "id": nombre,
            "label": _etiqueta_nodo(nodo),
            "rol": nodo.rol,
            "admite_snmp": "si" if nodo.admite_snmp else "no",
        }
        if grupo:
            datos["parent"] = grupo
        elementos.append(
            {
                "data": datos,
                "position": {"x": x, "y": y},
                "classes": f"rol-{nodo.rol.lower()}",
            }
        )
    for enlace in inventario.enlaces:
        elementos.append(
            {
                "data": {
                    "id": enlace.identificador,
                    "source": enlace.extremo_a.nodo,
                    "target": enlace.extremo_b.nodo,
                    "label": f"{enlace.extremo_a.interfaz} — {enlace.extremo_b.interfaz}",
                    "puerto_a": enlace.extremo_a.interfaz,
                    "puerto_b": enlace.extremo_b.interfaz,
                }
            }
        )
    firma = json.dumps(
        [
            [elemento["data"]["id"], elemento.get("position"), elemento["data"].get("parent")]
            for elemento in elementos
        ],
        sort_keys=True,
    )
    return elementos, firma


def _etiqueta_nodo(nodo) -> str:
    partes = [nodo.nombre, nodo.rol]
    if nodo.empresa:
        partes.append(nodo.empresa)
    if not nodo.admite_snmp:
        partes.append("sin SNMP")
    return "\n".join(partes)


def construir_hoja(inventario: Inventario, anotaciones: Anotaciones, enlaces_por_id: dict, nodos_estado: dict) -> list[dict]:
    hoja: list[dict] = [
        {
            "selector": "node",
            "style": {
                "label": "data(label)",
                "color": "#e8edf4",
                "text-outline-width": 2,
                "text-outline-color": "#0e1218",
                "font-size": 11,
                "text-wrap": "wrap",
                "text-max-width": 96,
                "background-color": "#5c6778",
                "width": 42,
                "height": 42,
            },
        },
        {
            "selector": "node[admite_snmp = 'no']",
            "style": {"shape": "round-rectangle", "background-color": "#5c6778", "width": 54, "height": 36},
        },
        {
            "selector": ":parent",
            "style": {
                "shape": "round-rectangle",
                "background-opacity": 0.08,
                "border-width": 1,
                "padding": 18,
                "text-valign": "top",
                "text-halign": "center",
                "font-size": 12,
                "text-margin-y": -2,
            },
        },
        {
            "selector": "edge",
            "style": {
                "curve-style": "bezier",
                "width": 2,
                "line-color": "#8b97a8",
                "label": "data(label)",
                "font-size": 9,
                "color": "#d5dbe6",
                "text-background-color": "#0e1218",
                "text-background-opacity": 0.9,
                "text-background-padding": 2,
                "text-rotation": "autorotate",
            },
        },
        {
            "selector": ":selected",
            "style": {"border-width": 3, "border-color": "#d6e4ff", "line-color": "#d6e4ff"},
        },
    ]
    for grupo in anotaciones.grupos.values():
        hoja.append(
            {
                "selector": f"node[id = '{grupo.identificador}']",
                "style": {
                    "background-color": grupo.borde,
                    "border-color": grupo.borde,
                    "color": grupo.etiqueta,
                },
            }
        )
    for nombre, nodo in inventario.nodos.items():
        if not nodo.admite_snmp:
            continue
        estado = nodos_estado.get(nombre, "UNKNOWN")
        hoja.append(
            {
                "selector": f"node[id = '{nombre}']",
                "style": {
                    "background-color": COLOR.get(estado, COLOR["UNKNOWN"]),
                    "shape": FORMA.get(estado, "hexagon"),
                    "label": f"{_etiqueta_nodo(nodo)}\n{MARCA.get(estado, estado)}",
                },
            }
        )
    for enlace in inventario.enlaces:
        observado = enlaces_por_id.get(enlace.identificador)
        estado = observado.estado if observado else "UNKNOWN"
        texto = f"{enlace.extremo_a.interfaz} — {enlace.extremo_b.interfaz} · {MARCA.get(estado, estado)}"
        hoja.append(
            {
                "selector": f"edge[id = '{enlace.identificador}']",
                "style": {
                    "line-color": COLOR.get(estado, COLOR["UNKNOWN"]),
                    "line-style": LINEA.get(estado, "dotted"),
                    "width": ANCHO.get(estado, 2),
                    "label": texto,
                },
            }
        )
    return hoja
```

#### `nms/snmp_manager.py`

```python
"""Consulta SNMPv2c con la API v3arch de PySNMP 7.

Los OID van numéricos. Si ifHCInOctets/ifHCOutOctets no existen, se usan los
contadores de 32 bits y la muestra queda marcada. Un contador que retrocede
o un sysUpTime que baja anulan la tasa de ese intervalo: no se publica una
velocidad negativa ni se compensa el desbordamiento.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field

from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    EndOfMibView,
    NoSuchInstance,
    NoSuchObject,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    get_cmd,
    walk_cmd,
)

OID_SYS_DESCR = "1.3.6.1.2.1.1.1.0"
OID_SYS_UPTIME = "1.3.6.1.2.1.1.3.0"
OID_SYS_NAME = "1.3.6.1.2.1.1.5.0"
OID_IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
OID_IF_ADMIN = "1.3.6.1.2.1.2.2.1.7"
OID_IF_OPER = "1.3.6.1.2.1.2.2.1.8"
OID_IF_IN_OCTETS = "1.3.6.1.2.1.2.2.1.10"
OID_IF_IN_ERRORS = "1.3.6.1.2.1.2.2.1.14"
OID_IF_OUT_OCTETS = "1.3.6.1.2.1.2.2.1.16"
OID_IF_OUT_ERRORS = "1.3.6.1.2.1.2.2.1.20"
OID_IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"
OID_IF_HC_IN = "1.3.6.1.2.1.31.1.1.1.6"
OID_IF_HC_OUT = "1.3.6.1.2.1.31.1.1.1.10"

REGISTRO = logging.getLogger("nms.snmp")
AUSENTES = (NoSuchObject, NoSuchInstance, EndOfMibView)
ENTEROS = {"Integer", "Integer32", "Counter32", "Counter64", "Gauge32", "TimeTicks", "Unsigned32"}
TEXTOS = {"OctetString", "DisplayString", "IpAddress"}


class ErrorAgente(RuntimeError):
    """El agente no contestó o rechazó la PDU."""


@dataclass
class LecturaContador:
    octetos_rx: int | None
    octetos_tx: int | None
    sys_uptime: int | None
    instante: float


@dataclass(frozen=True)
class Tasa:
    rx_bps: float | None
    tx_bps: float | None
    discontinuidad: bool


@dataclass
class MuestraInterfaz:
    indice: int
    nombre: str
    descripcion: str
    admin: int | None
    oper: int | None
    octetos_rx: int | None
    octetos_tx: int | None
    errores_rx: int | None
    errores_tx: int | None
    ancho_contador: int
    tasa_rx_bps: float | None = None
    tasa_tx_bps: float | None = None
    discontinuidad: bool = False
    estado: str = "UNKNOWN"


@dataclass
class MuestraNodo:
    nombre: str
    direccion: str | None
    alcanzable: bool
    error: str | None
    sys_name: str | None
    sys_descr: str | None
    sys_uptime: int | None
    instante: float
    marca_tiempo: str
    interfaces: dict[str, MuestraInterfaz] = field(default_factory=dict)
    ancho_contador: int = 64


def calcular_tasa(anterior: LecturaContador, actual: LecturaContador) -> Tasa:
    """Tasa por delta de octetos y de tiempo. None si no hay intervalo usable."""
    if (
        actual.sys_uptime is not None
        and anterior.sys_uptime is not None
        and actual.sys_uptime < anterior.sys_uptime
    ):
        return Tasa(None, None, True)
    delta_t = actual.instante - anterior.instante
    if delta_t <= 0:
        return Tasa(None, None, False)

    def una(antes: int | None, ahora: int | None) -> tuple[float | None, bool]:
        if antes is None or ahora is None:
            return None, False
        if ahora < antes:
            return None, True
        return (ahora - antes) * 8 / delta_t, False

    rx, corta_rx = una(anterior.octetos_rx, actual.octetos_rx)
    tx, corta_tx = una(anterior.octetos_tx, actual.octetos_tx)
    if corta_rx or corta_tx:
        return Tasa(None, None, True)
    return Tasa(rx, tx, False)


def muestra_inalcanzable(nombre: str, direccion: str | None, error: str, marca: str) -> MuestraNodo:
    return MuestraNodo(
        nombre=nombre,
        direccion=direccion,
        alcanzable=False,
        error=error,
        sys_name=None,
        sys_descr=None,
        sys_uptime=None,
        instante=time.monotonic(),
        marca_tiempo=marca,
        interfaces={},
        ancho_contador=64,
    )


def _sufijo(oid: str, prefijo: str) -> str | None:
    oid = oid.strip(".")
    prefijo = prefijo.strip(".")
    if oid.startswith(prefijo + "."):
        return oid[len(prefijo) + 1 :]
    return None


def _indice(oid: str, prefijo: str) -> int | None:
    sufijo = _sufijo(oid, prefijo)
    if sufijo and sufijo.isdigit():
        return int(sufijo)
    return None


def _bloques(oids: list[str], tamano: int):
    for inicio in range(0, len(oids), tamano):
        yield oids[inicio : inicio + tamano]


def _normalizar(valor):
    if valor is None or isinstance(valor, AUSENTES):
        return None
    nombre = type(valor).__name__
    if nombre in {"NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"}:
        return None
    if nombre in ENTEROS:
        return int(valor)
    if nombre in TEXTOS or hasattr(valor, "asOctets"):
        if nombre in ENTEROS:
            return int(valor)
        bruto = valor.asOctets() if hasattr(valor, "asOctets") else bytes(valor)
        if isinstance(bruto, bytes):
            return bruto.decode("utf-8", "replace")
    try:
        return int(valor)
    except (TypeError, ValueError):
        return str(valor)


def _texto_oid(identidad) -> str:
    if hasattr(identidad, "get_oid"):
        return ".".join(str(parte) for parte in identidad.get_oid())
    return str(identidad).strip(".")


class TransportePySnmp:
    """Una consulta síncrona por hilo, con su propio bucle asyncio y motor SNMP."""

    def consultar(
        self,
        direccion: str,
        puerto: int,
        comunidad: str,
        timeout: float,
        reintentos: int,
        oids: list[str],
        prefijos: list[str],
    ) -> dict[str, object]:
        try:
            return asyncio.run(
                self._consultar(direccion, puerto, comunidad, timeout, reintentos, oids, prefijos)
            )
        except ErrorAgente:
            raise
        except Exception as exc:
            raise ErrorAgente(self._mensaje(exc, comunidad)) from exc

    async def _consultar(
        self,
        direccion: str,
        puerto: int,
        comunidad: str,
        timeout: float,
        reintentos: int,
        oids: list[str],
        prefijos: list[str],
    ) -> dict[str, object]:
        motor = SnmpEngine()
        try:
            transporte = await UdpTransportTarget.create(
                (direccion, int(puerto)),
                timeout=float(timeout),
                retries=int(reintentos),
            )
            auth = CommunityData(comunidad, mpModel=1)
            contexto = ContextData()
            resultado: dict[str, object] = {}
            for bloque in _bloques(oids, 12):
                error_indication, error_status, _error_index, var_binds = await get_cmd(
                    motor,
                    auth,
                    transporte,
                    contexto,
                    *[ObjectType(ObjectIdentity(oid)) for oid in bloque],
                    lookupMib=False,
                )
                self._exigir(error_indication, error_status, comunidad)
                for var_bind in var_binds:
                    resultado[_texto_oid(var_bind[0])] = _normalizar(var_bind[1])
            for prefijo in prefijos:
                async for error_indication, error_status, _error_index, var_binds in walk_cmd(
                    motor,
                    auth,
                    transporte,
                    contexto,
                    ObjectType(ObjectIdentity(prefijo)),
                    lexicographicMode=False,
                    lookupMib=False,
                ):
                    self._exigir(error_indication, error_status, comunidad)
                    for var_bind in var_binds:
                        resultado[_texto_oid(var_bind[0])] = _normalizar(var_bind[1])
            return resultado
        finally:
            try:
                motor.close_dispatcher()
            except Exception:
                pass

    def _exigir(self, error_indication, error_status, comunidad: str) -> None:
        if error_indication:
            raise ErrorAgente(self._mensaje(error_indication, comunidad))
        if error_status:
            raise ErrorAgente(self._mensaje(error_status, comunidad))

    @staticmethod
    def _mensaje(error, comunidad: str) -> str:
        texto = str(error)
        if comunidad:
            texto = texto.replace(comunidad, "***")
        return texto


@dataclass
class _CacheIndices:
    mapa: dict[str, int]
    momento: float


class GestorSnmp:
    def __init__(
        self,
        comunidad: str,
        puerto: int = 161,
        timeout: float = 2,
        reintentos: int = 1,
        cache_segundos: float = 60,
        transporte=None,
    ) -> None:
        self.comunidad = comunidad
        self.puerto = puerto
        self.timeout = timeout
        self.reintentos = reintentos
        self.cache_segundos = cache_segundos
        self.transporte = transporte or TransportePySnmp()
        self._candado = threading.Lock()
        self._cache: dict[str, _CacheIndices] = {}
        self._ultimo_bueno: dict[str, MuestraNodo] = {}

    def consultar(self, nodo, interfaces_esperadas: list[str] | None = None, marca: str = "") -> MuestraNodo:
        from database import ahora_iso

        marca = marca or ahora_iso()
        if not nodo.direccion_gestion:
            return muestra_inalcanzable(nodo.nombre, None, "sin dirección de gestión", marca)
        try:
            escalares = self._pedir(nodo.direccion_gestion, [OID_SYS_DESCR, OID_SYS_UPTIME, OID_SYS_NAME], [])
            indices = self._indices(nodo, interfaces_esperadas or [])
            datos, ancho = self._contadores(nodo.direccion_gestion, list(indices.values()))
        except ErrorAgente as exc:
            REGISTRO.warning("SNMP sin respuesta de %s: %s", nodo.nombre, exc)
            return muestra_inalcanzable(nodo.nombre, nodo.direccion_gestion, str(exc), marca)

        interfaces: dict[str, MuestraInterfaz] = {}
        algun_32 = ancho == 32
        for nombre, indice in indices.items():
            hc_rx = _entero(datos.get(f"{OID_IF_HC_IN}.{indice}"))
            hc_tx = _entero(datos.get(f"{OID_IF_HC_OUT}.{indice}"))
            c32_rx = _entero(datos.get(f"{OID_IF_IN_OCTETS}.{indice}"))
            c32_tx = _entero(datos.get(f"{OID_IF_OUT_OCTETS}.{indice}"))
            if hc_rx is None and hc_tx is None:
                octetos_rx, octetos_tx, ancho_if = c32_rx, c32_tx, 32
                algun_32 = True
            else:
                octetos_rx, octetos_tx, ancho_if = hc_rx, hc_tx, 64
            interfaces[nombre] = MuestraInterfaz(
                indice=indice,
                nombre=nombre,
                descripcion=str(datos.get(f"{OID_IF_DESCR}.{indice}") or nombre),
                admin=_entero(datos.get(f"{OID_IF_ADMIN}.{indice}")),
                oper=_entero(datos.get(f"{OID_IF_OPER}.{indice}")),
                octetos_rx=octetos_rx,
                octetos_tx=octetos_tx,
                errores_rx=_entero(datos.get(f"{OID_IF_IN_ERRORS}.{indice}")),
                errores_tx=_entero(datos.get(f"{OID_IF_OUT_ERRORS}.{indice}")),
                ancho_contador=ancho_if,
            )
        sys_uptime = _entero(escalares.get(OID_SYS_UPTIME))
        sys_name = escalares.get(OID_SYS_NAME)
        sys_descr = escalares.get(OID_SYS_DESCR)
        muestra = MuestraNodo(
            nombre=nodo.nombre,
            direccion=nodo.direccion_gestion,
            alcanzable=True,
            error=None,
            sys_name=str(sys_name) if isinstance(sys_name, str) else None,
            sys_descr=str(sys_descr)[:240] if isinstance(sys_descr, str) else None,
            sys_uptime=sys_uptime,
            instante=time.monotonic(),
            marca_tiempo=marca,
            interfaces=interfaces,
            ancho_contador=32 if algun_32 else 64,
        )
        self._aplicar_tasas(muestra)
        return muestra

    def _aplicar_tasas(self, muestra: MuestraNodo) -> None:
        with self._candado:
            previo = self._ultimo_bueno.get(muestra.nombre)
            self._ultimo_bueno[muestra.nombre] = muestra
        if previo is None:
            return
        for nombre, iface in muestra.interfaces.items():
            anterior = previo.interfaces.get(nombre)
            if anterior is None:
                continue
            tasa = calcular_tasa(
                LecturaContador(anterior.octetos_rx, anterior.octetos_tx, previo.sys_uptime, previo.instante),
                LecturaContador(iface.octetos_rx, iface.octetos_tx, muestra.sys_uptime, muestra.instante),
            )
            iface.tasa_rx_bps = tasa.rx_bps
            iface.tasa_tx_bps = tasa.tx_bps
            iface.discontinuidad = tasa.discontinuidad

    def _indices(self, nodo, esperadas: list[str]) -> dict[str, int]:
        with self._candado:
            cache = self._cache.get(nodo.direccion_gestion)
            fresco = cache is not None and (time.monotonic() - cache.momento) < self.cache_segundos
            mapa = dict(cache.mapa) if fresco else None
        if mapa is not None and _cubre(mapa, esperadas):
            return mapa
        datos = self._pedir(nodo.direccion_gestion, [], [OID_IF_NAME, OID_IF_DESCR])
        por_nombre: dict[int, str] = {}
        por_descr: dict[int, str] = {}
        for oid, valor in datos.items():
            if not isinstance(valor, str) or not valor.strip():
                continue
            indice_nombre = _indice(oid, OID_IF_NAME)
            indice_descr = _indice(oid, OID_IF_DESCR)
            if indice_nombre is not None:
                por_nombre[indice_nombre] = valor.strip()
            elif indice_descr is not None:
                por_descr[indice_descr] = valor.strip()
        mapa = {}
        for indice, nombre in por_nombre.items():
            mapa.setdefault(nombre, indice)
        for indice, nombre in por_descr.items():
            mapa.setdefault(nombre, indice)
        for nombre, indice in list(mapa.items()):
            mapa.setdefault(nombre.lower(), indice)
        if mapa:
            with self._candado:
                self._cache[nodo.direccion_gestion] = _CacheIndices(dict(mapa), time.monotonic())
        return mapa

    def _contadores(self, direccion: str, indices: list[int]) -> tuple[dict, int]:
        if not indices:
            return {}, 64
        oids64 = []
        for indice in indices:
            oids64.extend(
                [
                    f"{OID_IF_ADMIN}.{indice}",
                    f"{OID_IF_OPER}.{indice}",
                    f"{OID_IF_IN_ERRORS}.{indice}",
                    f"{OID_IF_OUT_ERRORS}.{indice}",
                    f"{OID_IF_HC_IN}.{indice}",
                    f"{OID_IF_HC_OUT}.{indice}",
                    f"{OID_IF_DESCR}.{indice}",
                ]
            )
        try:
            datos = self._pedir(direccion, oids64, [])
        except ErrorAgente:
            return self._pedir(direccion, _oids_32(indices), []), 32
        if _sin_contadores_64(datos, indices):
            datos32 = self._pedir(direccion, _oids_32(indices), [])
            datos.update(datos32)
            return datos, 32
        faltan = [
            indice
            for indice in indices
            if datos.get(f"{OID_IF_HC_IN}.{indice}") is None and datos.get(f"{OID_IF_HC_OUT}.{indice}") is None
        ]
        if faltan:
            datos.update(self._pedir(direccion, _oids_octetos_32(faltan), []))
        return datos, 64

    def _pedir(self, direccion: str, oids: list[str], prefijos: list[str]) -> dict:
        if not oids and not prefijos:
            return {}
        return self.transporte.consultar(
            direccion,
            self.puerto,
            self.comunidad,
            self.timeout,
            self.reintentos,
            oids,
            prefijos,
        )


def _oids_32(indices: list[int]) -> list[str]:
    oids = []
    for indice in indices:
        oids.extend(
            [
                f"{OID_IF_ADMIN}.{indice}",
                f"{OID_IF_OPER}.{indice}",
                f"{OID_IF_IN_ERRORS}.{indice}",
                f"{OID_IF_OUT_ERRORS}.{indice}",
                f"{OID_IF_IN_OCTETS}.{indice}",
                f"{OID_IF_OUT_OCTETS}.{indice}",
                f"{OID_IF_DESCR}.{indice}",
            ]
        )
    return oids


def _oids_octetos_32(indices: list[int]) -> list[str]:
    oids = []
    for indice in indices:
        oids.extend([f"{OID_IF_IN_OCTETS}.{indice}", f"{OID_IF_OUT_OCTETS}.{indice}"])
    return oids


def _sin_contadores_64(datos: dict, indices: list[int]) -> bool:
    return all(
        datos.get(f"{OID_IF_HC_IN}.{indice}") is None and datos.get(f"{OID_IF_HC_OUT}.{indice}") is None
        for indice in indices
    )


def _entero(valor) -> int | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, str) and valor.isdigit():
        return int(valor)
    return None


def _cubre(mapa: dict[str, int], esperadas: list[str]) -> bool:
    for nombre in esperadas:
        if nombre not in mapa and nombre.lower() not in mapa:
            return False
    return True
```

#### `nms/poller.py`

```python
"""Sondeo en un hilo, independiente del navegador.

Dash solo lee la instantánea publicada. El sondeo no vive en un callback.
"""

from __future__ import annotations

import logging
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures.thread import _threads_queues, _worker
from dataclasses import dataclass

from incident_manager import GestorIncidentes, nodos_desde_muestras
from inventory import Inventario
from link_monitor import EnlaceObservado, clasificar_interfaz, evaluar
from snmp_manager import GestorSnmp, MuestraNodo, muestra_inalcanzable

REGISTRO = logging.getLogger("nms.sondeo")


class _GrupoDaemon(ThreadPoolExecutor):
    """Los hilos del pool son daemon: si no, pytest y el apagado se quedan esperando."""

    def _adjust_thread_count(self):
        if self._idle_semaphore.acquire(timeout=0):
            return

        def despertar(_, q=self._work_queue):
            q.put(None)

        if len(self._threads) < self._max_workers:
            hilo = threading.Thread(
                name="%s_%d" % (self._thread_name_prefix or self, len(self._threads)),
                target=_worker,
                args=(weakref.ref(self, despertar), self._work_queue, self._initializer, self._initargs),
            )
            hilo.daemon = True
            hilo.start()
            self._threads.add(hilo)
            _threads_queues[hilo] = self._work_queue


@dataclass
class Instantanea:
    marca_tiempo: str
    nodos: dict[str, MuestraNodo]
    enlaces: dict[str, EnlaceObservado]
    general: str = "sin datos"


def _general(inventario: Inventario, nodos: dict[str, MuestraNodo], enlaces: list[EnlaceObservado], hay_muestras: bool) -> str:
    if not hay_muestras:
        return "sin datos"
    caida = any(enlace.vigilado and enlace.estado == "DOWN" for enlace in enlaces)
    inalcanzable = any(muestra.alcanzable is False for muestra in nodos.values())
    if caida or inalcanzable:
        return "falla"
    degradado = any(
        enlace.vigilado and enlace.estado in {"ADMIN_DOWN", "DEGRADED", "UNKNOWN", "UNREACHABLE"}
        for enlace in enlaces
    )
    if degradado:
        return "degradado"
    return "operativo"


class Sondeador:
    def __init__(self, inventario: Inventario, snmp: GestorSnmp, incidentes: GestorIncidentes, intervalo: float, concurrencia: int) -> None:
        self.inventario = inventario
        self._snmp = snmp
        self._incidentes = incidentes
        self.intervalo = intervalo
        self._grupo = _GrupoDaemon(max_workers=max(1, concurrencia), thread_name_prefix="snmp")
        self._parar = threading.Event()
        self._candado = threading.Lock()
        self._hilo: threading.Thread | None = None
        self._cambio: dict[str, str] = {}
        self._estado_previo: dict[str, str] = {}
        self._actual = self._publicar({}, "", hay_muestras=False)

    def iniciar(self) -> None:
        if self._hilo and self._hilo.is_alive():
            return
        self._hilo = threading.Thread(target=self._bucle, name="sondeo-nms", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        self._grupo.shutdown(wait=False, cancel_futures=True)

    def instantanea(self) -> Instantanea:
        with self._candado:
            return self._actual

    def ejecutar_ciclo(self) -> Instantanea:
        from database import ahora_iso

        marca = ahora_iso()
        muestras: dict[str, MuestraNodo] = {}
        futuros = {
            self._grupo.submit(self._consultar, nodo, marca): nodo
            for nodo in self.inventario.nodos_snmp()
        }
        for futuro in as_completed(futuros):
            nodo = futuros[futuro]
            try:
                muestras[nodo.nombre] = futuro.result()
            except Exception as exc:
                REGISTRO.warning("Fallo al sondear %s: %s", nodo.nombre, exc)
                muestras[nodo.nombre] = muestra_inalcanzable(
                    nodo.nombre, nodo.direccion_gestion, str(exc), marca
                )
        for muestra in muestras.values():
            if not muestra.alcanzable:
                continue
            for iface in muestra.interfaces.values():
                iface.estado = clasificar_interfaz(iface.admin, iface.oper, False)
        enlaces = evaluar(self.inventario, muestras)
        for enlace in enlaces:
            previo = self._estado_previo.get(enlace.identificador)
            if previo != enlace.estado:
                self._cambio[enlace.identificador] = marca
                self._estado_previo[enlace.identificador] = enlace.estado
            enlace.ultimo_cambio = self._cambio.get(enlace.identificador)
        self._incidentes.procesar(nodos_desde_muestras(self.inventario, muestras), enlaces)
        self._registrar_sondeo(marca, muestras)
        return self._publicar(muestras, marca, hay_muestras=True, enlaces=enlaces)

    def _registrar_sondeo(self, marca: str, muestras: dict[str, MuestraNodo]) -> None:
        """Una línea por ciclo, sin comunidad, para comprobar el sondeo real."""
        partes = []
        for nombre in sorted(muestras):
            muestra = muestras[nombre]
            if muestra.alcanzable:
                partes.append(f"{nombre}:{muestra.sys_name or '?'}")
            else:
                partes.append(f"{nombre}:sin-respuesta")
        ether3 = ""
        pe1 = muestras.get("pe1")
        if pe1 is not None and pe1.alcanzable and "ether3" in pe1.interfaces:
            iface = pe1.interfaces["ether3"]
            ether3 = (
                f" pe1.ether3 ifIndex={iface.indice} admin={iface.admin}"
                f" oper={iface.oper} estado={iface.estado}"
            )
        REGISTRO.info("Sondeo SNMP %s: %s%s", marca, " ".join(partes), ether3)

    def _consultar(self, nodo, marca: str) -> MuestraNodo:
        return self._snmp.consultar(nodo, self.inventario.interfaces_de(nodo.nombre), marca)

    def _publicar(self, muestras, marca: str, hay_muestras: bool, enlaces=None) -> Instantanea:
        if enlaces is None:
            enlaces = evaluar(self.inventario, muestras)
        instantanea = Instantanea(
            marca_tiempo=marca,
            nodos=muestras,
            enlaces={enlace.identificador: enlace for enlace in enlaces},
            general=_general(self.inventario, muestras, enlaces, hay_muestras),
        )
        with self._candado:
            self._actual = instantanea
        return instantanea

    def _bucle(self) -> None:
        while not self._parar.is_set():
            inicio = time.monotonic()
            try:
                self.ejecutar_ciclo()
            except Exception:
                REGISTRO.exception("El ciclo de sondeo falló")
            restante = self.intervalo - (time.monotonic() - inicio)
            if self._parar.wait(max(0.0, restante)):
                break
```

#### `nms/link_monitor.py`

```python
"""Estados de interfaz y de enlace a partir del último sondeo.

El estado del enlace es el de los puertos declarados en la topología.
No es el estado de la VPN. Un agente que no responde deja el nodo en
UNREACHABLE y no convierte sus interfaces en DOWN.
"""

from __future__ import annotations

from dataclasses import dataclass

from inventory import Enlace, Inventario, Nodo
from snmp_manager import MuestraNodo

ESTADOS = ("UP", "DOWN", "ADMIN_DOWN", "DEGRADED", "UNKNOWN", "UNREACHABLE", "SIN_AGENTE")
FALLAS_ENLACE = {"DOWN", "ADMIN_DOWN", "DEGRADED"}

# Mayor número gana al correlacionar dos extremos con agente.
_PRIORIDAD = {
    "ADMIN_DOWN": 50,
    "DOWN": 40,
    "DEGRADED": 30,
    "UNREACHABLE": 20,
    "UNKNOWN": 10,
    "UP": 0,
    "SIN_AGENTE": -1,
}


def interfaz_excluida(nombre: str) -> bool:
    """Loopback y ether1 de gestión no abren incidentes."""
    base = nombre.strip().lower().split("/")[-1]
    return base in {"ether1", "lo", "loopback"} or base.startswith("loopback")


def clasificar_interfaz(admin: int | None, oper: int | None, nodo_inalcanzable: bool = False) -> str:
    if nodo_inalcanzable:
        return "UNREACHABLE"
    if admin == 2:
        return "ADMIN_DOWN"
    if admin == 3:
        return "DEGRADED"
    if oper == 1:
        return "UP"
    if oper == 2:
        return "DOWN"
    if oper in {3, 5, 7}:
        return "DEGRADED"
    return "UNKNOWN"


def correlacionar_enlace(
    estado_a: str,
    estado_b: str,
    snmp_a: bool,
    snmp_b: bool,
) -> tuple[str, str]:
    """Devuelve (estado del enlace, alcance).

    Con un solo extremo SNMP se usa ese extremo y el alcance queda en
    ``un_extremo``. El otro lado no recibe un estado inventado.
    """
    if snmp_a and not snmp_b:
        return estado_a, "un_extremo"
    if snmp_b and not snmp_a:
        return estado_b, "un_extremo"
    if not snmp_a and not snmp_b:
        return "UNKNOWN", "sin_snmp"
    relevantes = [estado for estado in (estado_a, estado_b) if estado != "SIN_AGENTE"]
    if not relevantes:
        return "UNKNOWN", "ambos_extremos"
    peor = max(relevantes, key=lambda estado: _PRIORIDAD.get(estado, 0))
    return peor, "ambos_extremos"


@dataclass
class ExtremoObservado:
    nodo: str
    interfaz: str
    estado: str
    tiene_snmp: bool


@dataclass
class EnlaceObservado:
    identificador: str
    extremo_a: ExtremoObservado
    extremo_b: ExtremoObservado
    estado: str
    alcance: str
    vigilado: bool
    ultimo_cambio: str | None = None


def _buscar(muestra: MuestraNodo, interfaz: str):
    if interfaz in muestra.interfaces:
        return muestra.interfaces[interfaz]
    for nombre, iface in muestra.interfaces.items():
        if nombre.lower() == interfaz.lower():
            return iface
    return None


def _estado_extremo(nodo: Nodo, interfaz: str, muestras: dict[str, MuestraNodo]) -> str:
    if not nodo.admite_snmp:
        return "SIN_AGENTE"
    muestra = muestras.get(nodo.nombre)
    if muestra is None:
        return "UNKNOWN"
    if not muestra.alcanzable:
        return "UNREACHABLE"
    iface = _buscar(muestra, interfaz)
    if iface is None:
        return "UNKNOWN"
    return clasificar_interfaz(iface.admin, iface.oper, False)


def enlace_vigilado(enlace: Enlace, nodos: dict[str, Nodo]) -> bool:
    for extremo in (enlace.extremo_a, enlace.extremo_b):
        nodo = nodos.get(extremo.nodo)
        if nodo and nodo.admite_snmp and not interfaz_excluida(extremo.interfaz):
            return True
    return False


def evaluar(inventario: Inventario, muestras: dict[str, MuestraNodo]) -> list[EnlaceObservado]:
    resultado: list[EnlaceObservado] = []
    for enlace in inventario.enlaces:
        nodo_a = inventario.nodos[enlace.extremo_a.nodo]
        nodo_b = inventario.nodos[enlace.extremo_b.nodo]
        estado_a = _estado_extremo(nodo_a, enlace.extremo_a.interfaz, muestras)
        estado_b = _estado_extremo(nodo_b, enlace.extremo_b.interfaz, muestras)
        estado, alcance = correlacionar_enlace(estado_a, estado_b, nodo_a.admite_snmp, nodo_b.admite_snmp)
        resultado.append(
            EnlaceObservado(
                identificador=enlace.identificador,
                extremo_a=ExtremoObservado(
                    enlace.extremo_a.nodo, enlace.extremo_a.interfaz, estado_a, nodo_a.admite_snmp
                ),
                extremo_b=ExtremoObservado(
                    enlace.extremo_b.nodo, enlace.extremo_b.interfaz, estado_b, nodo_b.admite_snmp
                ),
                estado=estado,
                alcance=alcance,
                vigilado=enlace_vigilado(enlace, inventario.nodos),
            )
        )
    return resultado
```

#### `nms/incident_manager.py`

```python
"""Confirmación, deduplicación y ciclo de vida de incidentes.

La primera lectura no avisa por sí sola: hace falta el umbral de muestras
consecutivas. Así el salto inicial unknown → estado no abre incidente hasta
que el fallo sigue ahí después de la ventana. Hay un incidente por enlace,
no uno por extremo. Si WhatsApp falla, la fila sigue existiendo.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime

from database import BaseDatos, ahora_iso
from link_monitor import FALLAS_ENLACE, EnlaceObservado
from notifier import formatear_mensaje
from snmp_manager import MuestraNodo


def formato_duracion(segundos: float | None) -> str:
    if segundos is None:
        return "en curso"
    total = max(0, int(segundos))
    minutos, resto = divmod(total, 60)
    horas, minutos = divmod(minutos, 60)
    if horas:
        return f"{horas} h {minutos} min {resto} s"
    if minutos:
        return f"{minutos} min {resto} s"
    return f"{resto} s"


@dataclass
class NodoObservado:
    nombre: str
    tiene_snmp: bool
    alcanzable: bool | None


@dataclass
class _Seguimiento:
    muestras_fallo: int = 0
    muestras_ok: int = 0
    incidente_id: int | None = None


class GestorIncidentes:
    def __init__(self, base: BaseDatos, notificador, umbral: int) -> None:
        self._base = base
        self._notificador = notificador
        self.umbral = max(1, umbral)
        self._candado = threading.Lock()
        self._seguimientos: dict[str, _Seguimiento] = {}
        for fila in base.abiertos():
            self._seguimientos[fila["clave"]] = _Seguimiento(
                muestras_fallo=self.umbral,
                incidente_id=fila["id"],
            )
        self._reintentar_pendientes()

    def procesar(self, nodos: list[NodoObservado], enlaces: list[EnlaceObservado]) -> None:
        with self._candado:
            vistos: set[str] = set()
            for nodo in nodos:
                if not nodo.tiene_snmp or nodo.alcanzable is None:
                    continue
                clave = f"dispositivo:{nodo.nombre}"
                if clave in vistos:
                    continue
                vistos.add(clave)
                self._seguir(
                    clave,
                    es_fallo=not nodo.alcanzable,
                    campos={
                        "tipo": "dispositivo",
                        "severidad": "critica",
                        "dispositivo": nodo.nombre,
                        "interfaz": None,
                        "enlace": None,
                        "estado_observado": "UNREACHABLE" if not nodo.alcanzable else "UP",
                        "detalle": f"{nodo.nombre} no responde a SNMP" if not nodo.alcanzable else "",
                    },
                )
            for enlace in enlaces:
                if not enlace.vigilado or enlace.identificador in vistos:
                    continue
                vistos.add(enlace.identificador)
                es_fallo = enlace.estado in FALLAS_ENLACE
                self._seguir(
                    f"enlace:{enlace.identificador}",
                    es_fallo=es_fallo,
                    campos={
                        "tipo": "admin_down" if enlace.estado == "ADMIN_DOWN" else "enlace",
                        "severidad": "advertencia" if enlace.estado in {"ADMIN_DOWN", "DEGRADED"} else "critica",
                        "dispositivo": _dispositivos(enlace),
                        "interfaz": _interfaces(enlace),
                        "enlace": enlace.identificador,
                        "estado_observado": enlace.estado,
                        "detalle": _detalle(enlace),
                    },
                )

    def listar(self, estado: str | None = None, dispositivo: str | None = None) -> list[dict]:
        filas = self._base.listar(None if not estado or estado == "todos" else estado)
        if dispositivo and dispositivo != "todos":
            filas = [fila for fila in filas if _coincide(fila, dispositivo)]
        for fila in filas:
            if fila["estado"] == "abierto" and fila.get("inicio"):
                inicio = datetime.fromisoformat(fila["inicio"])
                fin = datetime.now(inicio.tzinfo)
                fila["duracion_segundos"] = (fin - inicio).total_seconds()
        return filas

    def contar_abiertos(self) -> int:
        return self._base.contar_abiertos()

    def _seguir(self, clave: str, es_fallo: bool, campos: dict) -> None:
        seguimiento = self._seguimientos.setdefault(clave, _Seguimiento())
        if es_fallo:
            seguimiento.muestras_fallo += 1
            seguimiento.muestras_ok = 0
            if seguimiento.incidente_id is None and seguimiento.muestras_fallo >= self.umbral:
                self._abrir(seguimiento, clave, campos)
        else:
            seguimiento.muestras_ok += 1
            seguimiento.muestras_fallo = 0
            if seguimiento.incidente_id is not None and seguimiento.muestras_ok >= self.umbral:
                self._recuperar(seguimiento, campos)

    def _abrir(self, seguimiento: _Seguimiento, clave: str, campos: dict) -> None:
        marca = ahora_iso()
        ident = self._base.insertar_incidente({**campos, "clave": clave, "inicio": marca})
        seguimiento.incidente_id = ident
        self._avisar(ident, "deteccion", campos, marca, None)

    def _recuperar(self, seguimiento: _Seguimiento, campos: dict) -> None:
        ident = seguimiento.incidente_id
        fila = self._base.obtener(ident) if ident is not None else None
        marca = ahora_iso()
        duracion = None
        if fila and fila.get("inicio"):
            inicio = datetime.fromisoformat(fila["inicio"])
            duracion = (datetime.fromisoformat(marca) - inicio).total_seconds()
        if ident is not None:
            self._base.marcar_recuperado(ident, marca, duracion or 0)
            aviso = {
                **campos,
                "estado_observado": "recuperado",
                "dispositivo": (fila or {}).get("dispositivo") or campos.get("dispositivo"),
                "interfaz": (fila or {}).get("interfaz") or campos.get("interfaz"),
                "enlace": (fila or {}).get("enlace") or campos.get("enlace"),
            }
            self._avisar(ident, "recuperacion", aviso, marca, duracion)
        seguimiento.incidente_id = None
        seguimiento.muestras_ok = 0
        seguimiento.muestras_fallo = 0

    def _avisar(self, ident: int, fase: str, campos: dict, marca: str, duracion: float | None) -> None:
        texto = formatear_mensaje(
            fase=fase,
            identificador=ident,
            dispositivo=campos.get("dispositivo"),
            interfaz=campos.get("interfaz"),
            enlace=campos.get("enlace"),
            estado=campos.get("estado_observado") or "",
            marca_tiempo=marca,
            duracion=formato_duracion(duracion) if fase == "recuperacion" else None,
        )
        from notifier import ResultadoAviso

        try:
            resultado = self._notificador.enviar(texto)
        except Exception as exc:
            resultado = ResultadoAviso(False, None, "fallo", str(exc), "fallo")
        self._base.registrar_aviso(ident, fase, texto, resultado)

    def _reintentar_pendientes(self) -> None:
        for fila in self._base.pendientes_de_aviso():
            self._avisar(
                fila["id"],
                "deteccion",
                {
                    "dispositivo": fila.get("dispositivo"),
                    "interfaz": fila.get("interfaz"),
                    "enlace": fila.get("enlace"),
                    "estado_observado": fila.get("estado_observado"),
                },
                fila.get("inicio") or ahora_iso(),
                None,
            )


def _dispositivos(enlace: EnlaceObservado) -> str:
    nombres = []
    for extremo in (enlace.extremo_a, enlace.extremo_b):
        if extremo.tiene_snmp and extremo.nodo not in nombres:
            nombres.append(extremo.nodo)
    return ", ".join(nombres)


def _interfaces(enlace: EnlaceObservado) -> str:
    afectadas = [
        f"{extremo.nodo}:{extremo.interfaz}"
        for extremo in (enlace.extremo_a, enlace.extremo_b)
        if extremo.estado in FALLAS_ENLACE
    ]
    if not afectadas:
        afectadas = [
            f"{enlace.extremo_a.nodo}:{enlace.extremo_a.interfaz}",
            f"{enlace.extremo_b.nodo}:{enlace.extremo_b.interfaz}",
        ]
    return ", ".join(afectadas)


def _detalle(enlace: EnlaceObservado) -> str:
    return (
        f"{enlace.extremo_a.nodo}:{enlace.extremo_a.interfaz}={enlace.extremo_a.estado}; "
        f"{enlace.extremo_b.nodo}:{enlace.extremo_b.interfaz}={enlace.extremo_b.estado}; "
        f"alcance={enlace.alcance}"
    )


def _coincide(fila: dict, dispositivo: str) -> bool:
    texto = " ".join(
        parte
        for parte in (fila.get("dispositivo") or "", fila.get("enlace") or "", fila.get("interfaz") or "")
        if parte
    )
    tokens = {
        trozo.strip()
        for trozo in texto.replace(",", " ").replace(":", " ").replace("--", " ").split()
        if trozo.strip()
    }
    return dispositivo in tokens or dispositivo == fila.get("dispositivo")


def nodos_desde_muestras(inventario, muestras: dict[str, MuestraNodo]) -> list[NodoObservado]:
    observados = []
    for nodo in inventario.nodos.values():
        if not nodo.admite_snmp:
            observados.append(NodoObservado(nodo.nombre, False, None))
            continue
        muestra = muestras.get(nodo.nombre)
        if muestra is None:
            observados.append(NodoObservado(nodo.nombre, True, None))
        else:
            observados.append(NodoObservado(nodo.nombre, True, muestra.alcanzable))
    return observados
```

#### `nms/database.py`

```python
"""SQLite de incidentes. El registro no depende de que el aviso salga."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


def ahora_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class BaseDatos:
    def __init__(self, ruta: Path | str) -> None:
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self._candado = threading.Lock()
        self._conexion = sqlite3.connect(self.ruta, check_same_thread=False)
        self._conexion.row_factory = sqlite3.Row
        self._conexion.execute("PRAGMA journal_mode=WAL")
        self._crear()

    def _crear(self) -> None:
        self._conexion.executescript(
            """
            CREATE TABLE IF NOT EXISTS incidentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                clave TEXT NOT NULL,
                tipo TEXT NOT NULL,
                severidad TEXT NOT NULL,
                estado TEXT NOT NULL,
                dispositivo TEXT,
                interfaz TEXT,
                enlace TEXT,
                estado_observado TEXT NOT NULL,
                detalle TEXT,
                inicio TEXT NOT NULL,
                recuperacion TEXT,
                duracion_segundos REAL,
                notificacion_deteccion TEXT NOT NULL DEFAULT 'pendiente',
                notificacion_recuperacion TEXT,
                sid_deteccion TEXT,
                sid_recuperacion TEXT,
                estado_solicitud_deteccion TEXT,
                estado_solicitud_recuperacion TEXT,
                entregado_deteccion INTEGER NOT NULL DEFAULT 0,
                entregado_recuperacion INTEGER NOT NULL DEFAULT 0,
                error_notificacion TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS incidentes_abiertos_clave
                ON incidentes(clave) WHERE estado = 'abierto';
            CREATE TABLE IF NOT EXISTS avisos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incidente_id INTEGER NOT NULL,
                fase TEXT NOT NULL,
                texto TEXT,
                sid TEXT,
                estado_solicitud TEXT,
                entregado INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                creado TEXT NOT NULL
            );
            """
        )
        self._conexion.commit()

    def insertar_incidente(self, campos: dict) -> int:
        with self._candado:
            cursor = self._conexion.execute(
                """
                INSERT INTO incidentes (
                    clave, tipo, severidad, estado, dispositivo, interfaz, enlace,
                    estado_observado, detalle, inicio, notificacion_deteccion
                ) VALUES (?, ?, ?, 'abierto', ?, ?, ?, ?, ?, ?, 'pendiente')
                """,
                (
                    campos["clave"],
                    campos["tipo"],
                    campos["severidad"],
                    campos.get("dispositivo"),
                    campos.get("interfaz"),
                    campos.get("enlace"),
                    campos["estado_observado"],
                    campos.get("detalle"),
                    campos["inicio"],
                ),
            )
            self._conexion.commit()
            return int(cursor.lastrowid)

    def registrar_aviso(self, incidente_id: int, fase: str, texto: str, resultado) -> None:
        columna = "deteccion" if fase == "deteccion" else "recuperacion"
        with self._candado:
            self._conexion.execute(
                f"""
                UPDATE incidentes SET
                    notificacion_{columna} = ?,
                    sid_{columna} = ?,
                    estado_solicitud_{columna} = ?,
                    entregado_{columna} = ?,
                    error_notificacion = ?
                WHERE id = ?
                """,
                (
                    resultado.clasificacion,
                    resultado.sid,
                    resultado.estado_solicitud,
                    1 if resultado.entregado else 0,
                    resultado.error,
                    incidente_id,
                ),
            )
            self._conexion.execute(
                """
                INSERT INTO avisos (
                    incidente_id, fase, texto, sid, estado_solicitud, entregado, error, creado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    incidente_id,
                    fase,
                    texto,
                    resultado.sid,
                    resultado.estado_solicitud,
                    1 if resultado.entregado else 0,
                    resultado.error,
                    ahora_iso(),
                ),
            )
            self._conexion.commit()

    def marcar_recuperado(self, incidente_id: int, cuando: str, duracion: float) -> None:
        with self._candado:
            self._conexion.execute(
                """
                UPDATE incidentes
                SET estado = 'recuperado', recuperacion = ?, duracion_segundos = ?
                WHERE id = ? AND estado = 'abierto'
                """,
                (cuando, duracion, incidente_id),
            )
            self._conexion.commit()

    def abiertos(self) -> list[dict]:
        with self._candado:
            filas = self._conexion.execute(
                "SELECT * FROM incidentes WHERE estado = 'abierto' ORDER BY id"
            ).fetchall()
        return [dict(fila) for fila in filas]

    def pendientes_de_aviso(self) -> list[dict]:
        with self._candado:
            filas = self._conexion.execute(
                """
                SELECT * FROM incidentes
                WHERE estado = 'abierto'
                  AND notificacion_deteccion = 'pendiente'
                  AND sid_deteccion IS NULL
                """
            ).fetchall()
        return [dict(fila) for fila in filas]

    def obtener(self, incidente_id: int) -> dict | None:
        with self._candado:
            fila = self._conexion.execute(
                "SELECT * FROM incidentes WHERE id = ?", (incidente_id,)
            ).fetchone()
        return dict(fila) if fila else None

    def listar(self, estado: str | None = None) -> list[dict]:
        consulta = "SELECT * FROM incidentes"
        parametros: tuple = ()
        if estado and estado != "todos":
            consulta += " WHERE estado = ?"
            parametros = (estado,)
        consulta += " ORDER BY CASE estado WHEN 'abierto' THEN 0 ELSE 1 END, inicio DESC, id DESC"
        with self._candado:
            filas = self._conexion.execute(consulta, parametros).fetchall()
        return [dict(fila) for fila in filas]

    def contar_abiertos(self) -> int:
        with self._candado:
            fila = self._conexion.execute(
                "SELECT COUNT(*) AS n FROM incidentes WHERE estado = 'abierto'"
            ).fetchone()
        return int(fila["n"])

    def avisos_de(self, incidente_id: int) -> list[dict]:
        with self._candado:
            filas = self._conexion.execute(
                "SELECT * FROM avisos WHERE incidente_id = ? ORDER BY id", (incidente_id,)
            ).fetchall()
        return [dict(fila) for fila in filas]

    def cerrar(self) -> None:
        with self._candado:
            self._conexion.close()
```

#### `nms/notifier.py`

```python
"""Avisos desacoplados del gestor de incidentes.

WHATSAPP_ENABLED distinto de true deja el proceso en modo prueba y no llama
a Twilio. Un SID o un HTTP 201 no significan entrega: solo se marca entregado
si el estado consultado es delivered o read.
"""

from __future__ import annotations

from dataclasses import dataclass

ESTADOS_ENTREGADOS = {"delivered", "read"}


@dataclass(frozen=True)
class ResultadoAviso:
    entregado: bool
    sid: str | None
    estado_solicitud: str
    error: str | None
    clasificacion: str


def formatear_mensaje(
    *,
    fase: str,
    identificador: int | str,
    dispositivo: str | None,
    interfaz: str | None,
    enlace: str | None,
    estado: str,
    marca_tiempo: str,
    duracion: str | None = None,
) -> str:
    titulo = "RECUPERACIÓN" if fase == "recuperacion" else "INCIDENTE"
    lineas = [
        f"NMS mpls-nos · {titulo}",
        f"Identificador: {identificador}",
        f"Dispositivo: {dispositivo or '—'}",
        f"Interfaz: {interfaz or '—'}",
        f"Enlace: {enlace or '—'}",
        f"Estado: {estado}",
        "Detección: SNMP",
        f"Hora: {marca_tiempo}",
    ]
    if fase == "recuperacion":
        lineas.append(f"Duración: {duracion or '—'}")
    return "\n".join(lineas)


def _limpiar(texto: str | None, secreto: str) -> str | None:
    if texto is None:
        return None
    if secreto:
        return texto.replace(secreto, "***")
    return texto


def _canal(numero: str) -> str:
    numero = numero.strip()
    if numero.startswith("whatsapp:"):
        return numero
    return "whatsapp:" + numero


class NotificadorPrueba:
    """Genera el texto y no llama al proveedor."""

    def __init__(self, motivo: str = "modo_prueba") -> None:
        self.motivo = motivo
        self.textos: list[str] = []

    def enviar(self, texto: str) -> ResultadoAviso:
        self.textos.append(texto)
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud=self.motivo,
            error=None,
            clasificacion=self.motivo,
        )


class NotificadorWhatsAppTwilio:
    def __init__(self, cliente, origen: str, destino: str, reintentos: int = 2, token: str = "") -> None:
        self._cliente = cliente
        self._origen = _canal(origen)
        self._destino = _canal(destino)
        self._reintentos = max(1, reintentos)
        self._token = token

    def enviar(self, texto: str) -> ResultadoAviso:
        ultimo = "sin intento"
        for _ in range(self._reintentos):
            try:
                mensaje = self._cliente.messages.create(
                    to=self._destino,
                    from_=self._origen,
                    body=texto,
                )
                sid = getattr(mensaje, "sid", None)
                estado = str(getattr(mensaje, "status", "") or "")
                entregado = estado.lower() in ESTADOS_ENTREGADOS
                if sid and not entregado:
                    estado, entregado = self._comprobar(sid, estado)
                clasificacion = "entregada" if entregado else "aceptada"
                return ResultadoAviso(
                    entregado=entregado,
                    sid=str(sid) if sid else None,
                    estado_solicitud=estado or "accepted",
                    error=None,
                    clasificacion=clasificacion,
                )
            except Exception as exc:
                ultimo = _limpiar(str(exc), self._token) or "fallo del proveedor"
        return ResultadoAviso(
            entregado=False,
            sid=None,
            estado_solicitud="fallo",
            error=ultimo,
            clasificacion="fallo",
        )

    def _comprobar(self, sid: str, estado_previo: str) -> tuple[str, bool]:
        try:
            contexto = self._cliente.messages(sid)
            fresco = contexto.fetch()
            estado = str(getattr(fresco, "status", "") or estado_previo)
        except Exception:
            return estado_previo, False
        return estado, estado.lower() in ESTADOS_ENTREGADOS


def crear_notificador(configuracion):
    if not configuracion.whatsapp_habilitado:
        return NotificadorPrueba("modo_prueba")
    if not configuracion.credenciales_completas():
        return NotificadorPrueba("sin_credenciales")
    from twilio.http.http_client import TwilioHttpClient
    from twilio.rest import Client

    http = TwilioHttpClient(timeout=10, max_retries=0)
    cliente = Client(configuracion.twilio_sid, configuracion.twilio_token, http_client=http)
    return NotificadorWhatsAppTwilio(
        cliente,
        configuracion.twilio_desde,
        configuracion.twilio_hacia,
        reintentos=configuracion.reintentos_aviso,
        token=configuracion.twilio_token,
    )
```

#### `nms/app.py`

```python
"""Interfaz Dash. Los callbacks solo leen la última instantánea del sondeo."""

from __future__ import annotations

import logging
from pathlib import Path

import dash_cytoscape as cito
from dash import Dash, Input, Output, ctx, dcc, html, no_update

from config import cargar_configuracion
from database import BaseDatos
from incident_manager import GestorIncidentes, formato_duracion
from inventory import Inventario, cargar_inventario
from notifier import crear_notificador
from poller import Sondeador
from snmp_manager import GestorSnmp
from topology import MARCA, Anotaciones, cargar_anotaciones, construir_elementos, construir_hoja

CARPETA = Path(__file__).resolve().parent
REGISTRO = logging.getLogger("nms")

ADMIN = {1: "up", 2: "down", 3: "testing"}
OPER = {
    1: "up",
    2: "down",
    3: "testing",
    4: "unknown",
    5: "dormant",
    6: "notPresent",
    7: "lowerLayerDown",
}
ALCANCE = {
    "ambos_extremos": "los dos extremos SNMP",
    "un_extremo": "un extremo SNMP; el otro no tiene agente",
    "sin_snmp": "sin agente en los extremos",
}


def _tasa(bps: float | None, discontinuidad: bool) -> str:
    if discontinuidad:
        return "discontinuidad"
    if bps is None:
        return "sin dato"
    if bps < 1000:
        return f"{bps:.0f} bps"
    if bps < 1_000_000:
        return f"{bps / 1000:.1f} kbps"
    return f"{bps / 1_000_000:.2f} Mbps"


def _bytes(valor: int | None) -> str:
    if valor is None:
        return "—"
    return f"{valor:,}".replace(",", " ")


def _uptime(ticks: int | None) -> str:
    if ticks is None:
        return "—"
    segundos = int(ticks) // 100
    dias, resto = divmod(segundos, 86400)
    horas, resto = divmod(resto, 3600)
    minutos, seg = divmod(resto, 60)
    if dias:
        return f"{dias}d {horas}h {minutos}m"
    return f"{horas}h {minutos}m {seg}s"


def _aviso(fila: dict, fase: str) -> str:
    if fase == "recuperacion" and fila.get("estado") == "abierto":
        return "—"
    clave = "deteccion" if fase == "deteccion" else "recuperacion"
    clasificacion = fila.get(f"notificacion_{clave}") or "pendiente"
    sid = fila.get(f"sid_{clave}")
    solicitud = fila.get(f"estado_solicitud_{clave}")
    if fila.get(f"entregado_{clave}"):
        return f"entregada {sid or ''}".strip()
    if clasificacion == "modo_prueba":
        return "modo prueba, no enviado"
    if clasificacion == "sin_credenciales":
        return "sin credenciales"
    if clasificacion == "fallo":
        return "fallo de envío"
    if sid:
        return f"solicitud {solicitud or 'aceptada'} · {sid}"
    return clasificacion


def _chip(titulo: str, valor, clase: str = ""):
    return html.Div(
        className=f"chip {clase}".strip(),
        children=[html.Span(titulo, className="chip-titulo"), html.Strong(str(valor), className="chip-valor")],
    )


def _leyenda():
    items = [
        ("operativo", "operativo · línea continua"),
        ("caido", "caído · línea discontinua"),
        ("admin", "admin · línea discontinua, más gruesa"),
        ("degradado", "degradado · línea punteada"),
        ("desconocido", "desconocido / inalcanzable · línea punteada gris"),
    ]
    return html.Ul(
        className="leyenda",
        children=[html.Li(className=f"leyenda-{clase}", children=texto) for clase, texto in items],
    )


def _resumen(inventario: Inventario, sondeador: Sondeador, abiertos: int):
    foto = sondeador.instantanea()
    snmp = inventario.nodos_snmp()
    disponibles = sum(1 for nodo in snmp if foto.nodos.get(nodo.nombre) and foto.nodos[nodo.nombre].alcanzable)
    activos = sum(1 for enlace in foto.enlaces.values() if enlace.estado == "UP")
    afectados = sum(
        1
        for enlace in foto.enlaces.values()
        if enlace.vigilado and enlace.estado in {"DOWN", "ADMIN_DOWN", "DEGRADED", "UNREACHABLE"}
    )
    return html.Div(
        className="chips",
        children=[
            _chip("Laboratorio", inventario.nombre),
            _chip("Estado", foto.general, f"estado-{foto.general.replace(' ', '-')}"),
            _chip("Administrables", len(snmp)),
            _chip("Disponibles", disponibles),
            _chip("Enlaces activos", activos),
            _chip("Enlaces afectados", afectados),
            _chip("Incidentes abiertos", abiertos),
            _chip("Última actualización", foto.marca_tiempo or "aún no hay sondeo"),
        ],
    )


def _tabla_interfaces(muestra) -> html.Table:
    filas = []
    for nombre in sorted(muestra.interfaces):
        iface = muestra.interfaces[nombre]
        filas.append(
            html.Tr(
                children=[
                    html.Td(nombre),
                    html.Td(MARCA.get(iface.estado, iface.estado)),
                    html.Td(ADMIN.get(iface.admin, "—")),
                    html.Td(OPER.get(iface.oper, "—")),
                    html.Td(_bytes(iface.octetos_rx)),
                    html.Td(_bytes(iface.octetos_tx)),
                    html.Td(_tasa(iface.tasa_rx_bps, iface.discontinuidad)),
                    html.Td(_tasa(iface.tasa_tx_bps, iface.discontinuidad)),
                    html.Td(iface.errores_rx if iface.errores_rx is not None else "—"),
                    html.Td(iface.errores_tx if iface.errores_tx is not None else "—"),
                    html.Td("32 bits" if iface.ancho_contador == 32 else "64 bits"),
                ]
            )
        )
    return html.Table(
        className="tabla",
        children=[
            html.Thead(
                html.Tr(
                    [
                        html.Th(titulo)
                        for titulo in (
                            "Interfaz",
                            "Estado",
                            "Admin",
                            "Oper",
                            "Bytes rx",
                            "Bytes tx",
                            "Tasa rx",
                            "Tasa tx",
                            "Errores rx",
                            "Errores tx",
                            "Contador",
                        )
                    ]
                )
            ),
            html.Tbody(filas),
        ],
    )


def _incidentes_html(filas: list[dict]) -> html.Table:
    cuerpo = []
    for fila in filas:
        cuerpo.append(
            html.Tr(
                className=f"sev-{fila['severidad']} est-{fila['estado']}",
                children=[
                    html.Td(fila["id"]),
                    html.Td(fila["estado"]),
                    html.Td(fila["severidad"]),
                    html.Td(fila["tipo"]),
                    html.Td(fila.get("dispositivo") or "—"),
                    html.Td(fila.get("enlace") or fila.get("interfaz") or "—"),
                    html.Td(MARCA.get(fila.get("estado_observado"), fila.get("estado_observado"))),
                    html.Td(fila.get("inicio")),
                    html.Td(fila.get("recuperacion") or "—"),
                    html.Td(formato_duracion(fila.get("duracion_segundos"))),
                    html.Td(f"detección: {_aviso(fila, 'deteccion')} · recuperación: {_aviso(fila, 'recuperacion')}"),
                ],
            )
        )
    if not cuerpo:
        cuerpo.append(html.Tr([html.Td("Sin incidentes para este filtro", colSpan=11)]))
    return html.Table(
        className="tabla",
        children=[
            html.Thead(
                html.Tr(
                    [
                        html.Th(titulo)
                        for titulo in (
                            "Id",
                            "Estado",
                            "Severidad",
                            "Tipo",
                            "Dispositivo",
                            "Enlace",
                            "Observado",
                            "Inicio",
                            "Recuperación",
                            "Duración",
                            "WhatsApp",
                        )
                    ]
                )
            ),
            html.Tbody(cuerpo),
        ],
    )


def _panel_nodo(inventario: Inventario, sondeador: Sondeador, incidentes: GestorIncidentes, seleccionado: str | None):
    if not seleccionado or seleccionado not in inventario.nodos:
        if seleccionado:
            return html.P("Grupo de la topología. Elige un nodo o un enlace.")
        return html.P("Selecciona un router o un enlace.")
    nodo = inventario.nodos[seleccionado]
    foto = sondeador.instantanea()
    muestra = foto.nodos.get(nodo.nombre)
    if nodo.desplegado is None:
        despliegue = "despliegue no contrastado"
    elif nodo.desplegado:
        despliegue = "desplegado"
    else:
        despliegue = "declarado, no aparece en topology-data.json"
    piezas = [
        html.H3(nodo.nombre),
        html.P(f"Rol {nodo.rol} · empresa {nodo.empresa or '—'} · sede {nodo.sede or '—'}"),
        html.P(f"Gestión {nodo.direccion_gestion or '—'} · {nodo.kind} · {nodo.imagen or 'sin imagen'}"),
        html.P(despliegue),
    ]
    if not nodo.admite_snmp:
        piezas.append(html.P("Sin agente SNMP. No se inventa el estado de sus interfaces."))
    elif muestra is None:
        piezas.append(html.P("SNMP aún no consultado."))
    elif not muestra.alcanzable:
        piezas.append(html.P(f"SNMP inalcanzable. {muestra.error or ''} Las interfaces no se marcan caídas."))
    else:
        piezas.extend(
            [
                html.P(
                    f"SNMP operativo · sysName {muestra.sys_name or '—'} · uptime {_uptime(muestra.sys_uptime)} · consulta {muestra.marca_tiempo}"
                ),
                html.P(muestra.sys_descr or ""),
                _tabla_interfaces(muestra),
            ]
        )
        if muestra.ancho_contador == 32:
            piezas.insert(-1, html.P("Contadores de 32 bits: el agente no entregó ifHC*."))
    relacionados = [fila for fila in incidentes.listar(dispositivo=nodo.nombre) if fila["estado"] == "abierto"][:8]
    piezas.append(html.H4("Incidentes abiertos"))
    piezas.append(_incidentes_html(relacionados) if relacionados else html.P("Ninguno."))
    return html.Div(piezas)


def _panel_enlace(inventario: Inventario, sondeador: Sondeador, incidentes: GestorIncidentes, seleccionado: str | None):
    foto = sondeador.instantanea()
    enlace = foto.enlaces.get(seleccionado or "")
    if enlace is None:
        return html.P("Selecciona un enlace de la topología.")
    piezas = [
        html.H3(enlace.identificador),
        html.P(
            f"{enlace.extremo_a.nodo} {enlace.extremo_a.interfaz} ({MARCA.get(enlace.extremo_a.estado, enlace.extremo_a.estado)})"
            f" — {enlace.extremo_b.nodo} {enlace.extremo_b.interfaz} ({MARCA.get(enlace.extremo_b.estado, enlace.extremo_b.estado)})"
        ),
        html.P(f"Estado del enlace: {MARCA.get(enlace.estado, enlace.estado)} · {ALCANCE.get(enlace.alcance, enlace.alcance)}"),
        html.P("Este estado es el de los puertos, no el de la VPN."),
        html.P(f"Último cambio: {enlace.ultimo_cambio or '—'}"),
        html.P("Vigilado." if enlace.vigilado else "No abre incidente: loopback, gestión o sin agente."),
    ]
    relacionados = [fila for fila in incidentes.listar() if fila.get("enlace") == enlace.identificador][:8]
    piezas.append(html.H4("Incidentes del enlace"))
    piezas.append(_incidentes_html(relacionados) if relacionados else html.P("Ninguno."))
    return html.Div(piezas)


def crear_aplicacion(configuracion, inventario: Inventario, anotaciones: Anotaciones, sondeador: Sondeador, incidentes: GestorIncidentes) -> Dash:
    elementos, firma = construir_elementos(inventario, anotaciones)
    firma_publicada = {"valor": firma}
    foto = sondeador.instantanea()
    hoja = construir_hoja(inventario, anotaciones, foto.enlaces, _estados_visuales(inventario, foto))
    opciones_nodo = [{"label": "Todos los dispositivos", "value": "todos"}] + [
        {"label": nodo.nombre, "value": nodo.nombre} for nodo in inventario.nodos.values()
    ]
    aplicacion = Dash(
        __name__,
        assets_folder=str(CARPETA / "assets"),
        title=f"NMS {inventario.nombre}",
        update_title=None,
    )
    aplicacion.layout = html.Div(
        className="pagina",
        children=[
            html.Header(
                className="barra",
                children=[
                    html.Div(id="resumen", children=_resumen(inventario, sondeador, incidentes.contar_abiertos())),
                    html.A(
                        "Grafana",
                        href=configuracion.url_grafana,
                        target="_blank",
                        rel="noopener",
                        className="enlace-grafana",
                    ),
                ],
            ),
            _leyenda(),
            html.Div(
                className="cuerpo",
                children=[
                    html.Div(
                        className="mapa",
                        children=[
                            cito.Cytoscape(
                                id="topologia",
                                elements=elementos,
                                stylesheet=hoja,
                                layout={"name": "preset", "fit": True, "padding": 40},
                                style={"width": "100%", "height": "70vh"},
                                minZoom=0.15,
                                maxZoom=3.5,
                                userZoomingEnabled=True,
                                userPanningEnabled=True,
                                boxSelectionEnabled=True,
                                wheelSensitivity=0.2,
                            )
                        ],
                    ),
                    html.Aside(
                        className="lateral",
                        children=[
                            html.Section(id="panel-nodo", children=_panel_nodo(inventario, sondeador, incidentes, None)),
                            html.Section(id="panel-enlace", className="panel-enlace", children=_panel_enlace(inventario, sondeador, incidentes, None)),
                        ],
                    ),
                ],
            ),
            html.Section(
                className="incidentes",
                children=[
                    html.H2("Incidentes"),
                    html.Div(
                        className="filtros",
                        children=[
                            dcc.Dropdown(id="filtro-estado", options=[
                                {"label": "Todos", "value": "todos"},
                                {"label": "Abiertos", "value": "abierto"},
                                {"label": "Recuperados", "value": "recuperado"},
                            ], value="todos", clearable=False),
                            dcc.Dropdown(id="filtro-dispositivo", options=opciones_nodo, value="todos", clearable=False),
                        ],
                    ),
                    html.Div(id="tabla-incidentes", children=_incidentes_html(incidentes.listar())),
                ],
            ),
            dcc.Interval(id="reloj", interval=int(configuracion.intervalo * 1000), n_intervals=0),
            dcc.Store(id="seleccion"),
        ],
    )

    @aplicacion.callback(
        Output("seleccion", "data"),
        Input("topologia", "tapNodeData"),
        Input("topologia", "tapEdgeData"),
        prevent_initial_call=True,
    )
    def seleccionar(nodo, enlace):
        prop = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
        if prop.endswith("tapNodeData") and nodo and nodo.get("id"):
            return {"tipo": "nodo", "id": nodo["id"]}
        if prop.endswith("tapEdgeData") and enlace and enlace.get("id"):
            return {"tipo": "enlace", "id": enlace["id"]}
        return no_update

    @aplicacion.callback(
        Output("topologia", "elements"),
        Output("topologia", "stylesheet"),
        Output("resumen", "children"),
        Output("panel-nodo", "children"),
        Output("panel-enlace", "children"),
        Output("tabla-incidentes", "children"),
        Input("reloj", "n_intervals"),
        Input("seleccion", "data"),
        Input("filtro-estado", "value"),
        Input("filtro-dispositivo", "value"),
    )
    def refrescar(_n, seleccion, filtro_estado, filtro_dispositivo):
        foto = sondeador.instantanea()
        nuevos, firma = construir_elementos(inventario, anotaciones)
        salida_elementos = no_update
        if firma != firma_publicada["valor"]:
            firma_publicada["valor"] = firma
            salida_elementos = nuevos
        hoja_nueva = construir_hoja(inventario, anotaciones, foto.enlaces, _estados_visuales(inventario, foto))
        seleccionado = (seleccion or {}).get("id")
        tipo = (seleccion or {}).get("tipo")
        return (
            salida_elementos,
            hoja_nueva,
            _resumen(inventario, sondeador, incidentes.contar_abiertos()),
            _panel_nodo(inventario, sondeador, incidentes, seleccionado if tipo == "nodo" else None),
            _panel_enlace(inventario, sondeador, incidentes, seleccionado if tipo == "enlace" else None),
            _incidentes_html(incidentes.listar(filtro_estado, filtro_dispositivo)),
        )

    return aplicacion


def _estados_visuales(inventario: Inventario, foto) -> dict[str, str]:
    estados = {}
    for nombre, nodo in inventario.nodos.items():
        if not nodo.admite_snmp:
            continue
        muestra = foto.nodos.get(nombre)
        if muestra is None:
            estados[nombre] = "UNKNOWN"
        elif not muestra.alcanzable:
            estados[nombre] = "UNREACHABLE"
        else:
            estados[nombre] = _estado_nodo(foto, nombre)
    return estados


def _estado_nodo(foto, nombre: str) -> str:
    """El color del nodo resume sus puertos vigilados, no sustituye el panel."""
    estados = []
    for enlace in foto.enlaces.values():
        for extremo in (enlace.extremo_a, enlace.extremo_b):
            if extremo.nodo == nombre and extremo.tiene_snmp:
                estados.append(extremo.estado)
    if not estados:
        return "UNKNOWN"
    if any(estado == "DOWN" for estado in estados):
        return "DOWN"
    if any(estado == "ADMIN_DOWN" for estado in estados):
        return "ADMIN_DOWN"
    if any(estado == "DEGRADED" for estado in estados):
        return "DEGRADED"
    if all(estado == "UP" for estado in estados):
        return "UP"
    if any(estado == "UNREACHABLE" for estado in estados):
        return "UNREACHABLE"
    return "UNKNOWN"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    configuracion = cargar_configuracion()
    REGISTRO.info("Arranque %s", configuracion.texto_publico())
    inventario = cargar_inventario(configuracion.ruta_topologia, configuracion.ruta_despliegue)
    anotaciones = cargar_anotaciones(configuracion.ruta_anotaciones)
    base = BaseDatos(configuracion.ruta_sqlite)
    notificador = crear_notificador(configuracion)
    incidentes = GestorIncidentes(base, notificador, configuracion.muestras_incidente)
    snmp = GestorSnmp(
        configuracion.comunidad_snmp,
        configuracion.puerto_snmp,
        configuracion.timeout_snmp,
        configuracion.reintentos_snmp,
        configuracion.cache_indices_segundos,
    )
    sondeador = Sondeador(
        inventario,
        snmp,
        incidentes,
        configuracion.intervalo,
        configuracion.concurrencia,
    )
    sondeador.iniciar()
    aplicacion = crear_aplicacion(configuracion, inventario, anotaciones, sondeador, incidentes)
    try:
        aplicacion.run(host=configuracion.host, port=configuracion.puerto, debug=False, use_reloader=False)
    finally:
        sondeador.detener()


if __name__ == "__main__":
    main()
```

#### `nms/requirements.txt`

```text
dash==2.18.2
dash-cytoscape==1.0.2
pysnmp==7.1.35
pyasn1==0.6.5
PyYAML==6.0.4
python-dotenv==1.2.4
twilio==9.14.0
pytest==9.2.0
```

#### `nms/Dockerfile`

```dockerfile
# pysnmp y twilio traen ruedas para glibc. En Alpine suelen pedir compilador.
FROM python:3.12-slim

WORKDIR /opt/nms
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

EXPOSE 8050
CMD ["python", "-u", "app.py"]
```

#### `nms/compose.yml`

```yaml
# El servicio se une a la red de gestión del laboratorio. No monta docker.sock.
# Las variables de .env son opcionales; las de environment fijan rutas del contenedor
# y pisan un NMS_TOPOLOGIA relativo pensado para correr en el host.

name: mpls-nos-nms

services:
  nms:
    build:
      context: .
      dockerfile: Dockerfile
    image: mpls-nos-nms:local
    restart: unless-stopped
    ports:
      - "127.0.0.1:8050:8050"
    env_file:
      - path: .env
        required: false
    environment:
      NMS_HOST: 0.0.0.0
      NMS_PUERTO: "8050"
      NMS_TOPOLOGIA: /topologia/mpls-nos.clab.yml
      NMS_ANOTACIONES: /topologia/mpls-nos.clab.yml.annotations.json
      NMS_SQLITE: /opt/nms/datos/nms.sqlite
    volumes:
      - ../mpls-nos.clab.yml:/topologia/mpls-nos.clab.yml:ro
      - ../mpls-nos.clab.yml.annotations.json:/topologia/mpls-nos.clab.yml.annotations.json:ro
      - ./datos:/opt/nms/datos
    networks:
      - gestion
    healthcheck:
      test:
        - CMD
        - python
        - -c
        - import urllib.request; urllib.request.urlopen("http://127.0.0.1:8050/", timeout=3)
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 25s

networks:
  gestion:
    external: true
    name: mpls-nos-mgmt
```

#### `nms/.env.example`

```bash
# Copia este archivo a nms/.env. No pongas secretos en el ejemplo.

NMS_INTERVALO=5
NMS_CONCURRENCIA=8
NMS_SNMP_TIMEOUT=2
NMS_SNMP_REINTENTOS=1
NMS_MUESTRAS_INCIDENTE=3
NMS_HOST=0.0.0.0
NMS_PUERTO=8050
NMS_COMUNIDAD_SNMP=mpls-ro
NMS_SNMP_PUERTO=161
NMS_GRAFANA_URL=http://127.0.0.1:3001
NMS_TOPOLOGIA=../mpls-nos.clab.yml
NMS_ANOTACIONES=../mpls-nos.clab.yml.annotations.json
# Opcional. Distingue declarado de desplegado. No es la fuente de los enlaces.
# NMS_TOPOLOGY_DATA=../clab-mpls-nos/topology-data.json
NMS_SQLITE=datos/nms.sqlite
NMS_CACHE_INDICES=60
NMS_NOTIFICACION_REINTENTOS=2

# Solo el valor true envía WhatsApp. Cualquier otro valor queda en modo prueba.
# El proveedor de este despliegue es meta. Si la variable falta, CallMeBot
# conserva la prioridad anterior cuando hay apikey y teléfono.
WHATSAPP_ENABLED=true
WHATSAPP_PROVIDER=meta
META_API_VERSION=v25.0
META_PHONE_NUMBER_ID=000000000000000
META_WABA_ID=000000000000000
META_ACCESS_TOKEN=REEMPLAZAR_CON_TOKEN
META_WHATSAPP_TO=520000000000
```

El ejemplo usa un token ficticio. El código vigente del aviso, con Meta como proveedor principal, está en `nms/notifier.py`. Los listados de código de este anexo son el corte de cuando se pegaron.

#### `nms/.dockerignore`

```text
.env
datos
__pycache__
.pytest_cache
*.pyc
```

## Anexo B. Fragmentos .rsc nuevos

### SNMP, DHCP y NAT

#### `configs/snmp/agente.rsc`

```text
# SNMPv2c de solo lectura para el laboratorio.
# SNMPv3 con authPriv es la opción de producción: autenticación y cifrado
# por usuario, sin comunidad en claro. Este laboratorio no lo configura.
# RouterOS 7.24.5 no lista snmp en /ip service. El agente queda en la VRF
# mgmt, la comunidad solo acepta 172.20.22.0/24 y no tiene escritura.
# La regla de input cierra el UDP 161 que pudiera llegar por otra VRF.
/snmp set enabled=yes vrf=mgmt
/snmp community add name=mpls-ro addresses=172.20.22.0/24 security=none read-access=yes write-access=no
/snmp community disable [find where name=public]
/ip firewall filter add chain=input action=drop protocol=udp dst-port=161 src-address=!172.20.22.0/24 comment=snmp-solo-gestion
```

#### `configs/dhcp/ce1.rsc`

```text
# DHCP de la sucursal A, solo en ether3. El pool no incluye la reserva.
/ip pool add name=lan-clientes ranges=10.10.10.100-10.10.10.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.10.10.0/24 gateway=10.10.10.1 dns-server=10.10.10.1
/ip dhcp-server lease add address=10.10.10.10 mac-address=02:10:10:00:00:0a server=lan comment=pc-a
```

#### `configs/dhcp/ce2.rsc`

```text
# DHCP del centro de datos A, solo en ether3.
/ip pool add name=lan-clientes ranges=10.20.20.100-10.20.20.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.20.20.0/24 gateway=10.20.20.1 dns-server=10.20.20.1
/ip dhcp-server lease add address=10.20.20.10 mac-address=02:20:20:00:00:0a server=lan comment=srv-a
```

#### `configs/dhcp/ce-b1.rsc`

```text
# DHCP de la sucursal B, solo en ether3. Misma LAN que A, otro dominio L2.
/ip pool add name=lan-clientes ranges=10.10.10.100-10.10.10.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.10.10.0/24 gateway=10.10.10.1 dns-server=10.10.10.1
/ip dhcp-server lease add address=10.10.10.10 mac-address=02:10:10:00:00:0b server=lan comment=pc-b
```

#### `configs/dhcp/ce-b2.rsc`

```text
# DHCP del centro de datos B, solo en ether3. El /32 de srv-b no sale de aquí.
/ip pool add name=lan-clientes ranges=10.20.20.100-10.20.20.200
/ip dhcp-server add name=lan interface=ether3 address-pool=lan-clientes lease-time=10m authoritative=yes disabled=no
/ip dhcp-server network add address=10.20.20.0/24 gateway=10.20.20.1 dns-server=10.20.20.1
/ip dhcp-server lease add address=10.20.20.10 mac-address=02:20:20:00:00:0b server=lan comment=srv-b
```

#### `configs/nat/ce1.rsc`

```text
# Documentación 203.0.113.0/24 hacia inet. Sin ruta por defecto.
# El filtro hacia-pe sigue rechazando todo lo que no es 10.10.10.0/24.
/ip address add address=203.0.113.1/24 interface=ether4 network=203.0.113.0
/ip firewall nat add chain=srcnat action=masquerade out-interface=ether4 src-address=10.10.10.0/24 comment=sucursal-a-inet
```

#### `configs/nat/ce-b1.rsc`

```text
# Documentación 198.51.100.0/24 hacia inet. Sin ruta por defecto.
# El filtro hacia-pe sigue rechazando todo lo que no es 10.10.10.0/24.
/ip address add address=198.51.100.1/24 interface=ether4 network=198.51.100.0
/ip firewall nat add chain=srcnat action=masquerade out-interface=ether4 src-address=10.10.10.0/24 comment=sucursal-b-inet
```

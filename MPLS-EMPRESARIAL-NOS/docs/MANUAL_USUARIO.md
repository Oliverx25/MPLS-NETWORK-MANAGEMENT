# Manual de usuario del NMS

El NMS muestra la topología del laboratorio `mpls-nos` y el estado que el sondeo SNMP acaba de leer. No configura los routers y no sustituye a Grafana. Grafana sigue en <http://127.0.0.1:3001>. El NMS está en <http://127.0.0.1:8050>.

## Abrirlo

En la máquina donde corre Docker:

```bash
cd /home/oliverx25/MPLS-NETWORK-MANAGEMENT/MPLS-EMPRESARIAL-NOS
docker compose -f nms/compose.yml up -d --build
```

El navegador de esa máquina abre <http://127.0.0.1:8050>. El puerto está atado a `127.0.0.1`: desde otra máquina de la red no se alcanza directo.

Si se trabaja con Cursor por SSH, el navegador local necesita el reenvío:

1. En el panel de puertos de Cursor, reenviar el puerto remoto `8050`.
2. O desde el equipo local: `ssh -L 8050:127.0.0.1:8050 usuario@servidor`.
3. Abrir <http://127.0.0.1:8050>.

Grafana se reenvía igual, con el puerto `3001`. El enlace «Grafana» de la barra superior abre `http://127.0.0.1:3001`. En la corrida del 2026-12-07 ese tablero responde, y su mapa no dibuja el nodo `inet` porque la topología de Grafana no se volvió a exportar.

## Qué se ve

La barra resume el laboratorio, el estado general, cuántos routers con SNMP están disponibles, cuántos enlaces están activos o afectados, los incidentes abiertos y la hora de la última muestra. La página se refresca cada 5 s. El mapa no se redibuja entero en cada ciclo: cambian los colores y las clases.

El mapa sale de `mpls-nos.clab.yml`. Incluye los ocho routers, los cuatro clientes e `inet`, y los grupos de sede (empresa A y empresa B, sucursal y centro de datos). Se puede hacer zoom, mover el lienzo y seleccionar un nodo o un enlace.

| Color del enlace | Lectura |
| --- | --- |
| Línea continua | Operativo |
| Línea discontinua | Caído |
| Línea discontinua más gruesa | Apagado por el administrador |
| Línea punteada | Degradado |
| Línea punteada gris | Desconocido o inalcanzable |

Un cliente o `inet` no tienen agente SNMP. El panel lo dice y no inventa el estado de sus interfaces. El estado de un enlace hacia un cliente es el del puerto del CE.

Al elegir un router, el panel muestra rol, empresa, sede, IP de gestión, `sysName`, descripción, tiempo encendido y la tabla de interfaces: admin, oper, bytes, tasa, errores y si el contador es de 32 o de 64 bits. La tasa aparece a partir de la segunda muestra. El estado del enlace es el de los puertos, no el de la VPN: un enlace puede verse operativo y, aun así, un ping de la otra empresa puede fallar por la VRF.

## Incidentes

La tabla de abajo lista lo que SQLite ha guardado. Se puede filtrar por abiertos, recuperados o por dispositivo. Cada fila trae severidad, tipo, dispositivo, interfaz o enlace, inicio, recuperación, duración y el resultado del aviso.

Hace falta que el fallo se repita en tres muestras seguidas (unos 15 s con el intervalo de 5 s) para abrir el incidente, y otras tres muestras sanas para cerrarlo. La primera lectura al arrancar no abre un incidente por sí sola. Hay un incidente por enlace, no uno por cada extremo. `ether1` y la loopback no abren incidente: son gestión.

Para ensayar la caída del camino principal, sin dejar la interfaz apagada:

```bash
ESPERA_CAIDA=35 bash scripts/simular-falla-pe1-ether3.sh
```

`ESPERA_CAIDA` son segundos extra con `pe1 ether3` deshabilitada, para que el NMS alcance el umbral. El valor por defecto es 0 y solo hace la comprobación SNMP de infraestructura. Un `trap` vuelve a habilitar `ether3` aunque el script se interrumpa. No deshabilitar `ether1`: es la gestión.

## Notificaciones

El registro del incidente no depende de que el aviso salga. El texto sigue siendo el de la alerta MPLS: identificador, dispositivo, interfaz, enlace, estado, detección SNMP y hora; en la recuperación, también la duración.

El canal de la entrega es WhatsApp por CallMeBot. CallMeBot sí respondió. Faltan la apikey y el teléfono en `nms/.env` (`CALLMEBOT_APIKEY` y `CALLMEBOT_PHONE`). Hasta que esas dos variables estén rellenas, el NMS no llama a CallMeBot y no marca el aviso como entregado. WAP-01 no se marca como enviado: sigue pendiente.

El orden es: CallMeBot, si `WHATSAPP_ENABLED=true` y el proveedor es `callmebot` (o el proveedor está vacío y hay apikey y teléfono); si no, Meta, si está configurado; si no, Twilio, si está configurado; si no, Telegram, si está configurado; si no, modo prueba.

### WhatsApp (CallMeBot)

1. Copiar `nms/.env.example` a `nms/.env`. `WHATSAPP_ENABLED=true` y `WHATSAPP_PROVIDER=callmebot` ya vienen puestos.
2. Pegar en `CALLMEBOT_APIKEY` la apikey que CallMeBot envió por WhatsApp. No pegarla en el chat. No versionar `nms/.env`.
3. Rellenar `CALLMEBOT_PHONE` solo con dígitos y código de país, sin `+` y sin espacios. La forma es 521 seguido de 10 dígitos.
4. Reiniciar solo el NMS: `docker compose -f nms/compose.yml up -d --build`.
5. El aviso queda entregado solo si CallMeBot responde HTTP 200 y el texto contiene «message sent», «message queued» o «queued». Si el cuerpo dice error o el HTTP no es 200, no se marca entregado y el incidente sigue registrado.

### WhatsApp (API de Meta)

Respaldo. No es el canal de la entrega mientras CallMeBot esté listo.

1. Crear la app en developers.facebook.com, añadir el producto WhatsApp y copiar el token temporal y el identificador del número de prueba.
2. Registrar el celular propio para recibir el código y escribirle «hola» a ese número de prueba para abrir la ventana de 24 horas. El token temporal caduca en unas 24 h.
3. En `nms/.env` (no se versiona), rellenar `META_WHATSAPP_TOKEN`, `META_WHATSAPP_PHONE_NUMBER_ID` y `META_WHATSAPP_TO` (solo dígitos). Dejar `WHATSAPP_PROVIDER` vacío o poner `meta`. Poner `WHATSAPP_ENABLED=true`. Reiniciar solo el NMS: `docker compose -f nms/compose.yml up -d --build`.
4. El aviso queda entregado solo si Graph responde HTTP 200 y trae `messages[0].id`. Ese id se guarda donde iría el SID. Si Meta responde error (ventana de 24 h o token caducado), no se marca entregado y el incidente sigue registrado.

### Telegram (respaldo)

1. En Telegram, abrir @BotFather y crear el bot. El token no se pega en el chat ni se versiona.
2. Abrir el chat de ese bot y enviar `/start`.
3. En el navegador, abrir `https://api.telegram.org/bot<token>/getUpdates` y copiar el `id` del chat.
4. Copiar `nms/.env.example` a `nms/.env` (ese archivo no se versiona) y rellenar `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`. Poner `TELEGRAM_ENABLED=true` y dejar `WHATSAPP_ENABLED=false`. Reiniciar solo el NMS: `docker compose -f nms/compose.yml up -d --build`.
5. Provocar un incidente de prueba, por ejemplo con `ESPERA_CAIDA=35 bash scripts/simular-falla-pe1-ether3.sh`. El aviso queda entregado solo si Telegram responde `ok: true` y devuelve `message_id`. Ese identificador se guarda donde iría el SID de Twilio. Si `ok` no es true, no se marca entregado.

### WhatsApp (Twilio)

No es el canal de la entrega: el sandbox no contestó. Solo entra si `WHATSAPP_PROVIDER=twilio` y las credenciales están completas. Un identificador de Twilio o un HTTP 201 no significan entrega: el NMS solo marca entregado si el estado consultado es `delivered` o `read`. WAP-01 y WAP-02 siguen pendientes.

Para dejarlo preparado, cuando Meta no esté en uso:

1. Crear una cuenta en Twilio y anotar el Account SID y el Auth Token. Esos valores no se guardan en Git.
2. Activar el sandbox de WhatsApp en la consola de Twilio. El sandbox entrega un número de origen y un código de alta.
3. Desde el teléfono que va a recibir los avisos, enviar al sandbox el mensaje de alta que indique Twilio (suele ser `join` seguido del código). Hasta que el sandbox acepte ese teléfono, los mensajes hacia él no salen.
4. En `nms/.env`, rellenar `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM` (el número del sandbox, con prefijo `whatsapp:`) y `TWILIO_WHATSAPP_TO` (el teléfono vinculado, también con `whatsapp:`). Poner `WHATSAPP_PROVIDER=twilio`, `WHATSAPP_ENABLED=true` y dejar `TELEGRAM_ENABLED=false`. Reiniciar el contenedor: `docker compose -f nms/compose.yml up -d`.
5. Provocar un incidente de prueba, por ejemplo con `ESPERA_CAIDA=35 bash scripts/simular-falla-pe1-ether3.sh`, y comprobar en la tabla que el aviso deja de decir «modo prueba». El mensaje de prueba también se puede mirar en el registro de mensajes de la consola de Twilio.
6. Respetar la ventana de conversación del sandbox. Twilio solo entrega la plantilla de sesión mientras la conversación sigue abierta (en el sandbox, después de que el usuario escribió, la ventana es de 24 horas; si vence, hay que volver a enviar el `join` o un mensaje desde el teléfono). Fuera de esa ventana el proveedor rechaza el envío aunque las variables estén bien. Los casos WAP-01 y WAP-02 siguen pendientes: en este entorno el sandbox no contestó.

`.env` está en `.gitignore`. El ejemplo no lleva secretos.

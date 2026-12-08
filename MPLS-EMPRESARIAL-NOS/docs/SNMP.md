# SNMP en los CHR del laboratorio

El agente es el de RouterOS 7.24.5. No se instala Net-SNMP dentro del CHR. La comunidad de laboratorio es `mpls-ro`, de solo lectura, y solo acepta consultas desde `172.20.22.0/24`. El agente queda en la VRF `mgmt`, que es la de `ether1`. Las LAN `10.10.10.0/24` y `10.20.20.0/24` no están en esa VRF.

RouterOS 7.24.5 no publica un servicio llamado `snmp` en `/ip service` (comprobado en la auditoría, con el agente todavía apagado). Por eso el `.rsc` no hace `/ip service set snmp`: esa orden fallaría el import. La restricción equivalente es la pareja de `addresses` en la comunidad y `vrf=mgmt`, más una regla de input que descarta UDP/161 cuyo origen no sea `172.20.22.0/24`. La comunidad `public` queda deshabilitada. No hay escritura (`write-access=no`), así que un SET no está permitido.

El `ifIndex` no se adivina. `ether3` no es el índice 3: en la API REST de PE1, antes de este cambio, ether3 era el objeto `*4`. El sondeo tiene que recorrer `ifName` (`1.3.6.1.2.1.31.1.1.1.1`) y usar ese índice para `ifAdminStatus`, `ifOperStatus` e `ifHCInOctets`.

## SNMPv3 en producción

En una red real no se deja una comunidad SNMPv2c, aunque sea de solo lectura y esté filtrada por subred: viaja en claro y cualquiera que la conozca puede leer el equipo. La recomendación es SNMPv3 con nivel `authPriv`: un usuario distinto de la comunidad, autenticación (SHA-256 o superior) y cifrado (AES). En RouterOS eso se configura en `/snmp community` con `security=private`, protocolo de autenticación y protocolo de cifrado. Las claves no van al repositorio; el NMS las leería de un secreto fuera de Git. Este laboratorio no crea ese usuario ni esas claves. Tampoco se envían traps ni se acepta SET.

# API de SmartOLT — lo que ya se verificó en vivo

SmartOLT administra las ONUs autorizadas en la OLT de fibra. Se integra para
convertir el diagnóstico ciego actual (`ping_cliente` vía WispHub) en uno
concluyente: distinguir equipo sin energía, sin señal óptica, señal débil, o
equipo sano (la falla está en otro lado).

**Misma regla que con WispHub: la documentación es una hipótesis.** Todo lo de
abajo se verificó contra la instancia real de Rapilink el 14/08/2026, no se
tomó de la página de developers (que además es JS-rendered, igual que WispHub
— el HTML crudo no trae nada).

## Auth

Header **`X-Token: <api_key>`** — no `Authorization`, no prefijo `Bearer`.
Confirmado: `Authorization: Bearer ...` no se probó porque `X-Token` funcionó
al primer intento contra `/api/system/get_olts`.

`nucleo/herramientas/http.py::headers_de()` fija hoy el nombre del header en
`Authorization` — hace falta el campo `auth_header` configurable (ver plan).

## Límite de tasa — confirmado por cabecera, no por la doc de terceros

> **ACTUALIZADO 19/10/2026, dos lecturas de la cabecera el mismo día que no
> coinciden**: `X-RateLimit-Limit: 500` en la corrida del script del
> verificador (quedaban 468 de 500) y `1000` en una llamada a
> `get_all_onus_details` horas después (quedaban 933 de 1000). El límite no
> es un número fijo de la cuenta --puede variar por endpoint o con el tiempo,
> no se sabe cuál--: se lee la cabecera de cada respuesta, no este párrafo, y
> para presupuestar se toma el menor medido, 500.

**1.000 llamadas/hora**, no 15 — la cifra de 15/hora que circulaba por
búsqueda web era de un caso de uso masivo específico, no el límite de cuenta.
Cada respuesta trae `X-RateLimit-Limit: 1000` y `X-RateLimit-Remaining`, así
que se puede monitorear en vivo sin adivinar.

Con el uso real del asistente (una consulta puntual por conversación de
soporte), 1.000/hora es holgadísimo. La preocupación de caché del plan
original (pensada para 15/hora) ya no aplica al camino conversacional.

## El sobre de respuesta

`{"response_code": "success", "status": true, ...}` en éxito;
`{"status": false, "error": "...", "error_code": ...}` en error, con
**HTTP distinto de 200** (probado: 400 para parámetro inválido). A diferencia
del `arp_ping` de WispHub, no encontré todavía un caso de error disfrazado de
200 — pero solo se probó el camino de "serial inválido", no todos los errores
posibles. No dar por cerrado el riesgo.

Cada endpoint envuelve el dato en su propia clave de primer nivel
(`onu_details`, `onus`, `onu_status`, `onu_signal`) — igual que BottleCRM,
cada endpoint tiene su propio sobre, no asumir un patrón común entre ellos.

## Endpoints verificados (agosto 2026)

| Endpoint | Método | Verificado | Nota |
|---|---|---|---|
| `/api/system/get_olts` | GET | Sí, 14/08/2026 | Sin parámetros. 2 OLTs en Rapilink, ambas Huawei. **No usar como heartbeat** — el proveedor lo pide explícito en la doc que pegó el usuario |
| `/api/onu/get_onu_details/{sn}` | GET | Sí, 14/08/2026 | Detalle completo — ver tabla de campos abajo |
| `/api/onu/get_onu_status/{sn}` | GET | Sí, 14/08/2026 | Minimal: solo `onu_status`, `last_status_change`. Sin PII |
| `/api/onu/get_onu_signal/{sn}` | GET | Sí, 14/08/2026 | Solo señal — el más liviano para un cliente final, sin PII |
| `/api/onu/get_all_onus_details` | GET | Sí, con cautela | Masivo. Ver "Filtros" abajo — **no usar en el camino conversacional** |
| `/api/onu/reboot/{onu_id}` | POST | **NO ejecutado, pero documentado por el proveedor** (el usuario pego el contrato oficial) | `{"status": true, "response": "Device reboot command sent"}`. Sincrono en el sentido de "el comando se mando", NO en el de "la ONU ya reinicio" -- son cosas distintas. 400 si: falta el id, no existe la ONU, o la OLT no pudo procesar el comando. Sin body, sin confirmacion adicional |
| `/api/system/get_outage_pons/{olt_id}` | GET | Sí, 14/08/2026 | **Resuelve la regla del splitter (G-GO-11) sin reconstruirla a mano** -- ver seccion propia abajo |
| `/api/system/get_odbs/{zona_id opcional}` | GET | Documentado, no llamado | Metadata de cada ODB (splitter fisico): id, nombre, lat/long, zona. Coordenadas de la CAJA, no del cliente -- mucho menos sensible |
| `/api/onu/get_onu_full_status_info/{sn}` | GET | Sí, 14/08/2026 | **El mas completo. Reemplaza a `get_onu_details`+`get_onu_signal` para el diagnostico real** -- ver seccion propia abajo. ~10s de latencia, el proveedor pide no usarlo en polling/bulk |
| `/api/onu/get_onu_router_hosts/{onu_external_id}` | GET | Sí, 24/09/2026 | Equipos conectados al router del cliente, vía TR-069. **Exige `tr069: "Enabled"` en la ONU — 4 de 5.061 en Rapilink.** Ver sección propia abajo |
| `/api/onu/get_onus_by_pon_port/...` | GET | Probado, **no existe** | 405 "Unknown method" |
| `/api/onu/get_onus_by_olt_board_port/...` | GET | Probado, **no existe** | 405 "Unknown method" |

## `get_outage_pons` — verificado contra una caída real (18/08/2026), y la latencia de agrupación

Consultado en vivo mientras 8 ONUs de la OLT 3 (Rapilink) estaban caídas de
verdad — no una prueba armada. La forma de la respuesta:

```json
{
  "response": {
    "total_pons": 1,
    "sections": [
      {"key": "partial_los", "group_by": "pon", "groups": [
        {"label": "1/3", "sublabel": "VINA DEL REY", "pon_count": 1,
         "subscribers": 8, "since": "2026-08-17 16:22:51",
         "pons": [{"alert_kind": "partial_los",
                    "partial_started_at": "2026-08-17 16:22:51",
                    "partial_last_seen_at": "2026-08-18 15:34:10",
                    "olt_id": "3", "board": "1", "port": "3",
                    "total_onus": "103", "los_count": "8",
                    "power_count": "4", "offline_count": "7",
                    "affected_onus": 8, "affected_percent": 7.8,
                    "odb_name": "CTO 56", "odb_count": 23, ...}]}
      ]},
      {"key": "los", "groups": []},
      {"key": "power", "groups": []},
      {"key": "offline", "groups": []}
    ],
    "stale": {"pon_count": 0, "subscribers": 0, "groups": []},
    "unreachable_olts": []
  }
}
```

Coincide exacto con el panel de SmartOLT (mismos 8 afectados, mismo 7.8%,
mismo board/puerto) — la API no es una versión resumida o con retraso de lo
que se ve en pantalla, es la misma fuente.

**`partial_started_at` es preciso al minuto, no una estimación.** Resuelve
la duda que quedaba abierta: si el timestamp de una caída agrupada era
confiable. Lo es.

**Latencia de agrupación: 2 a 5 minutos, según los desarrolladores de
SmartOLT** (dato del proveedor, comunicado directo — no medido por este
proyecto cronometrando una caída desde que arranca, que sigue siendo la
verificación pendiente si alguna vez hay oportunidad de observar una en
vivo desde el minuto cero). Implicación de diseño: cualquier lógica que
consulte este endpoint para decidir "¿esto es una falla de red o del
cliente?" no puede tratar una respuesta vacía en los primeros ~5 minutos
de un reporte como "confirmado que no es de red" — es inconclusa, no
negativa, en esa ventana.

Secciones separadas por tipo de alerta: `partial_los` (parcial, como este
caso), `los` (loss of signal total), `power` (corte de energía),
`offline`. Todas vacías = sin incidentes activos en esa OLT, forma de
respuesta limpia también en ese caso (verificado en agosto con las 2 OLTs
en cero).

## El identificador — el hallazgo más importante del sondeo

**`sn_onu` de WispHub funciona DIRECTO como identificador de SmartOLT** —
para la enorme mayoría. No hace falta traducir a un `onu_id` interno.
Verificado con `HWTCAF721761` (Carlos Eliecer Diaz Lazo, id_servicio 6580 en
WispHub): `get_onu_details` lo aceptó y devolvió exactamente ese cliente.

⚠️ **Corrección (15/08/2026): `sn` y `unique_external_id` NO siempre son el
mismo valor.** Esta sección afirmaba que sí, y es falso para una minoría que
igual importa. Medido sobre las 4.966 ONUs de la OLT 3:

| | ONUs | Forma que acepta el endpoint |
|---|---|---|
| `sn == unique_external_id` | 4.898 | la corta (`HWTCA6FB5263`) |
| `sn != unique_external_id` | **68** | **solo la hexadecimal** (`44433930E681213E`) |

La forma hexadecimal es la representación GPON estándar: los 4 primeros
caracteres del serial son el fabricante en ASCII, y ahí van como hex
(`"DC90"` → `44 43 39 30`). El resto queda igual.

**Por qué importa**: WispHub guarda la forma CORTA, y las herramientas
inyectan esa. Para esas 68 ONUs el endpoint responde **HTTP 400** y el cliente
se queda sin diagnóstico con un error que no explica nada. No son ONUs
huérfanas: se confirmaron tres con cliente real en WispHub (id_servicio 1805,
1872, 2186), dos de ellos **activos**.

Resuelto con `Herramienta.reintentar_identificador_como: {sn_onu: gpon_hex}`
(ver `nucleo/config/schema.py`): si la llamada falla, se reintenta UNA vez con
la forma convertida. No se puede usar siempre la hexadecimal — para las otras
4.898 la válida es la corta.

**Método del valor imposible aplicado al identificador** (no a un filtro,
al identificador mismo — es la variante que corresponde cuando lo que hay que
verificar es "¿me deja pedir la ONU de cualquiera?"):

```
serial real (HWTCAF721761)      -> HTTP 200, datos del cliente correcto
serial imposible (ZZZZ00000000) -> HTTP 400 "Invalid parameters"
```

**Sirve** — el endpoint valida el identificador, no lo ignora. Esto simplifica
el diseño: no hace falta la cadena de captura `sn_onu → onu_id` que el plan
dejaba como contingencia principal.

⚠️ **Cobertura de la llave: 68%, no 100%.** Ver el hallazgo en
`.claude/skills/wisphub-api/SKILL.md` — 1.299 de 4.163 clientes activos no
tienen `sn_onu` en WispHub. Para ese tercio, cualquier herramienta de SmartOLT
no tiene con qué consultar.

## Link directo a la ONU en el panel de SmartOLT — util para `soporte`, no para el asistente

Documentado por el proveedor junto a `get_onu_details` (agosto 2026, no
verificado en un navegador todavia -- es UI, no API, "el metodo del valor
imposible" no aplica igual):

```
https://{subdominio}.smartolt.com/onu/details/{onu_external_id}
```

Con `sn_onu` (=`onu_external_id`) se arma sin llamar a la API. Sirve para un
"ver en SmartOLT" en la pantalla de un colaborador (ficha del cliente, o el
detalle de un ticket) -- un atajo a la vista completa del proveedor cuando
el catalogo del asistente no cubre lo que hace falta (ej. cambiar
`configuration_method`, ver el historial completo). NO es para `cliente_final`
(requiere login de SmartOLT, y es panorama interno de red) ni para que el
asistente lo devuelva en una conversacion -- es un link de interfaz, no un
dato de una herramienta.

## Campos de `get_onu_details` — con qué cuidado

Registro real completo, filtrado a lo relevante (60+ campos totales, no
todos abajo):

| Campo | Valor de ejemplo | Peligro |
|---|---|---|
| `name` | `"CARLOS ELIECER DIAZ LAZO"` | 🔴 **Nombre completo del cliente, en el registro de la ONU.** Mismo riesgo que WispHub — nunca a `cliente_final`, y pensarlo dos veces incluso para `soporte` |
| `address` | `""` (vacío en este caso; el campo existe) | 🔴 Dirección — no confirmado con un caso poblado, pero el campo existe |
| `latitude` / `longitude` | `None` en este caso | 🔴 GPS — mismo campo que `coordenadas` de WispHub, mismo criterio RNF-01 |
| `password` / `username` | `None` en este caso | 🔴 Credenciales — el campo existe aunque vacío acá |
| `contact` | `""` | 🟡 Probable teléfono/contacto |
| `zone_name` | `"CANDELARIA 2"` | 🟡 Topología de red, no personal |
| `odb_name` | `""` | 🟢 Nombre de la caja/splitter — útil para diagnóstico, no personal |
| `olt_id`, `olt_name`, `board`, `port`, `onu` | `3`, `"OLT-RAPILINKSAS_X7"`, `4`, `14`, `17` | 🟡 Topología — necesaria para `soporte`, no para `cliente_final` |
| `status` | `"Online"` / `"Offline"` | 🟢 Necesario para el diagnóstico |
| `signal` | `"Very good"` | 🟢 **SmartOLT ya clasifica la señal en texto** — no hace falta que el modelo interprete el dBm, se puede mostrar directo |
| `signal_1310` | `-23.98` (dBm) | 🟡 Ver nota de wavelength abajo |
| `signal_1490` | `-21.74` (dBm) | 🟡 Ver nota de wavelength abajo |
| `distance` | `"4289"` (metros, inferido) | 🟢 Sin riesgo |
| `last_status_change` | timestamp | 🟢 Sirve para distinguir corte reciente de intermitencia vieja |

⚠️ **Los timestamps de SmartOLT vienen en hora LOCAL de la instancia
(`-05:00`), no en UTC.** `get_onu_status` devuelve `last_status_change`
*sin* offset (`"2026-08-15 18:00:25"`) y `get_onu_full_status_info` sí lo
trae (`"2026-08-15 18:04:39-05:00"`) — el mismo instante, escrito de dos
formas, por dos endpoints del mismo proveedor.

Costó una conclusión equivocada el 15/08/2026: se comparó un
`last_status_change` de las `18:00` contra timestamps de la base (que van
en UTC, `23:0x`) y se dio por sentado que el reinicio había sido "horas
antes". Eran **cinco minutos** antes. Con eso se descartó por error la
causa real de un caso dorado en rojo, que era justamente la ONU recién
reiniciada. Sumar 5 horas antes de comparar contra cualquier otra fuente.

**Resuelto en el motor el 06/10/2026 — ya no hace falta sumar a mano.**
`api.py::_con_zona_declarada` le pone el offset explícito a
`last_status_change` antes de que salga del motor, así que lo que llega a una
pantalla o a una orden de trabajo es un instante inequívoco. Dos cosas que
importan de cómo quedó:

- **La zona es configuración, no un valor fijo.** Sale de
  `SMARTOLT_ZONA_HORARIA` en las variables del tenant y, si no está, de
  `zona_horaria` de la empresa. Una instancia en otro país se resuelve desde
  la interfaz. *(Es un supuesto declarado: la zona de la instancia del
  proveedor se asume igual a la de la empresa salvo que la variable diga otra
  cosa. No está medido contra la instancia de Rapilink — el valor que llega no
  dice en qué zona está, que es precisamente el problema.)*
- **Lo que NO hace: adivinar.** Sin zona resoluble, o con un formato
  ilegible, el valor sale **crudo**. Un instante sin zona que se muestra como
  tal es honesto; uno al que se le inventó la zona afirma un momento que puede
  estar cinco horas corrido, y eso no lo nota nadie.

Guarda: `tests/test_hora_del_proveedor_lleva_zona.py` (10 afirmaciones,
verificada hacia atrás con dos mutaciones). Del lado de la app de campo,
`core/tiempo/momento_leido.dart` sigue distinguiendo un instante con zona de
uno sin ella — **las fichas congeladas antes de esta fecha siguen crudas**, así
que las dos formas conviven y van a seguir conviviendo.

| `authorization_date` | timestamp | 🟢 Sin riesgo |

**Medido el 03/12/2026** (ONU del servicio de prueba 5832, verificador-de-api, para el censo con PON):
`olt_id`, `board` y `port` llegan como **cadenas** (`'4'`, `'0'`, `'10'`), no como enteros. **`board`
puede ser `'0'`**: un `valor or ""` sobre un entero lo borraría, así que se tratan siempre como texto
(`censo_de_caja._pon_de`). `odb_name` existe entre las 87 claves, pero esta ONU lo trae `""`: que el
campo exista no quiere decir que la ONU tenga caja cargada.

**`get_onu_signal/{sn}` es el candidato natural para `cliente_final`**: devuelve
`onu_signal` (clasificación en texto), `onu_signal_1310`, `onu_signal_1490` —
nada de nombre, dirección, ni topología. Más limpio que filtrar
`get_onu_details` después.

## La IP del cliente: dos campos que MIDEN COSAS DISTINTAS, no confundirlos

Hallazgo corregido el 14/08/2026 -- la primera version de esta seccion
concluia "SmartOLT no trae la IP, salvo 1 ONU de prueba en modo OMCI" y
estaba **mal**, por confundir dos campos con nombre parecido:

| Campo | Endpoint | Lo que se midio | Conclusion |
|---|---|---|---|
| `wan_mode` / `ip_address` | `get_onu_details`, `get_all_onus_details` | **4.966 ONUs, TODA la OLT `olt_id=3`**: 4.953 en `"Setup via ONU webpage"`, 12 en blanco, 1 en `"Static"` -- CERO en OMCI, `ip_address` siempre `None` | Este campo especifico esta vacio para practicamente cualquier ONU real. Sigue siendo cierto, pero **no es la pregunta que importa** |
| `ONU details.Management mode` | `get_onu_full_status_info` | **Muestra de 10 ONUs reales (no de prueba)**: las 10 en `"OMCI"`. `ONU WAN Interfaces.IPv4 address` poblado en 8 de esas 10 | Este es el campo que de verdad decide si la IP esta visible -- y para la gran mayoria de clientes reales, SI lo esta |

**La leccion, no solo el dato**: dos campos con nombres parecidos
(`wan_mode` vs `Management mode`) en dos endpoints distintos del MISMO
proveedor pueden medir cosas completamente distintas. Medir uno y sacar una
conclusion sobre el otro sin verificar es exactamente el error que esta
skill entera existe para evitar -- y aca se cometio una vez, hay que
tenerlo presente.

**Para consultar la IP de un cliente real, dos fuentes validas**:
- **WispHub** (`GET /api/clientes/?id_servicio=N`, campo `ip`) -- rapido,
  siempre disponible, confirmado que coincide exacto con SmartOLT cuando
  se cruzaron (`172.16.26.143` en ambos para id_servicio 6580 / `HWTCAF721761`).
- **SmartOLT** (`get_onu_full_status_info/{sn}` -> `full_status_json["ONU
  WAN Interfaces"]["IPv4 address"]`) -- mismo dato, pero paga el costo de
  ~10s de latencia de ese endpoint. Sin motivo para preferirlo sobre
  WispHub solo para la IP; tiene sentido si de todas formas se esta
  llamando a ese endpoint por el diagnostico de causa de caida (ver abajo).

## `get_onu_full_status_info` -- estructura completa verificada (14/08/2026)

`full_status_json` tiene 7 secciones, cada una un dict de un nivel (con
espacios en las claves, no rompe la notacion con punto de
`nucleo/seguridad/listas_blancas.py` -- `"ONU details.Last down cause"`
funciona tal cual):

- `Optical status`: `Rx optical power(dBm)`, `Tx optical power(dBm)`,
  `Temperature(C)`, `OLT Rx ONT optical power(dBm)`, `CATV Rx optical power(dBm)`.
- `ONU CATV port`: `Port State`.
- `ONU details`: `Control flag`, `Run state`, `Match state`,
  `ONT distance(m)`, `SN`, `Management mode`, `Description` (nombre del
  cliente -- PII, mismo criterio que `name` en `get_onu_details`),
  **`Last down cause`** (ver el mapeo dying-gasp/LOSi-LOBi mas arriba en
  esta skill), `Last up time`, `Last down time`, `ONT online duration`,
  mas config de linea (perfil, FEC, QoS) que es topologia de red, no dato
  de diagnostico.
- `History`: LISTA (no dict) de hasta 10 eventos `{Auth at, Offline at,
  Cause}` -- no accesible con la notacion con punto de un nivel, solo
  `Last down cause` (el mas reciente) es directamente utilizable hoy.
- `ONU WAN Interfaces`: `IPv4 address`, `Subnet mask`, `Default gateway`,
  `Manage VLAN`, `MAC address`, mas un artefacto de serializacion (`"2":
  {"[]": "0"}`) que hay que ignorar, no es un campo real.
- `ONU LAN Interfaces status`: por puerto, `Link state` (up/down) -- sirve
  para saber si hay un cable conectado al puerto LAN, mas alla del estado
  optico.
- `MACs on OLT from this ONU`: direcciones MAC vistas en el puerto -- topologia,
  no diagnostico de cliente.

El identificador se pasa SIN guion (`CDTC505AEAFF`, no `CDTC-505AEA-FF`) --
mismo formato de 12 caracteres que documenta la skill `wisphub-api`.

## ⚠️ 1310 vs 1490 — inferido por convención GPON, NO verificado empíricamente

> **VERIFICADO el 19/10/2026 cruzando dos endpoints sobre la ONU de prueba**:
> `get_onu_signal` devolvió `onu_signal_1490 = -19.5 dBm`, `onu_signal_1310 =
> -20.87 dBm` y `onu_signal_value = "-19.5 dBm / -20.87 dBm"`, y en la misma
> corrida `get_onu_full_status_info` dio `Rx optical power(dBm) = -19.50` y
> `OLT Rx ONT optical power(dBm) = -20.87`. O sea: **1490 es lo que recibe la
> ONU (bajada) y 1310 lo que recibe la OLT (subida)**, y el texto
> "-a / -b dBm" que el ISP copia en los tickets es ONU / OLT, en ese orden.

Downstream (OLT→ONU) es 1490nm, upstream (ONU→OLT) es 1310nm por estándar
GPON. La señal que le interesa a G-GO-04 ("ONT del cliente: −8 a −25 dBm") es
la que **recibe la ONT**, o sea la de bajada: **`signal_1490`**.

Con el único caso sano medido (`signal_1490=-21.74`, `signal_1490=-21.8` en
la segunda lectura — fluctúa entre llamadas, normal), el valor cae dentro del
rango aceptable, consistente con `signal: "Very good"`. Pero **no se cruzó
contra un caso de señal mala real** para confirmar el umbral exacto. Antes de
fijar `signal_1490` como LA métrica en el catálogo, vale confirmarlo con
alguien técnico de Rapilink o con un caso real de señal débil.

## Offline SÍ distingue el motivo — pero no en el endpoint que se probó primero

`get_onu_status`/`get_onu_details` (los livianos) solo dan `"Offline"`, un
único estado sin causa -- eso SÍ se confirmó y sigue siendo cierto para esos
dos endpoints puntuales. **Pero `get_onu_full_status_info` sí trae la causa**,
en `ONU details.Last down cause` y en el `History` completo (10 eventos, cada
uno con su `Cause`). Valores reales vistos en la instancia de Rapilink:

| `Last down cause` | Qué significa | Mapeo a G-GO-04 |
|---|---|---|
| `dying-gasp` | La ONU avisó que se quedó sin energía justo antes de apagarse (mecanismo estándar GPON) | Corte de luz en la casa del cliente -- LED POWER apagado. **Concluyente** |
| `ONT LOSi/LOBi alarm` | Loss Of Signal / Loss Of Burst -- dejó de llegar señal óptica | **AMBIGUO**: fibra cortada / falla NAP (LED LOS rojo) **o** equipo apagado o desenchufado. Ver abajo |
| `ONT LOFi alarm` | Loss Of Frame -- perdió sincronía, también óptico | Mismo grupo que LOS, y con la misma ambigüedad |
| `"ONU is currently online"` | No es una causa de caída, es el estado del evento más reciente cuando está en línea | — |

⚠️ **La asimetría que importa: `dying-gasp` concluye, `LOS` no.** El
dying-gasp es un aviso de **mejor esfuerzo** -- la ONU lo manda *si llega a
hacerlo*, con la energía que le queda en el capacitor. Si el equipo se apaga
de golpe, o alguien lo desenchufa, ese aviso nunca sale, y la OLT solo
registra que dejó de recibir luz: **exactamente lo mismo que ve con la fibra
cortada.**

Consecuencia práctica, reportada desde la operación de Rapilink (agosto
2026): `LOS` aparece seguido en equipos que en realidad estaban
**desconectados de la corriente**. Concluir "fibra cortada" a partir de un
`LOS` manda visitas técnicas a casas donde solo había que enchufar el equipo.

Entonces: con `dying-gasp` se puede afirmar el corte de energía sin preguntar
nada. Con `LOS`/`LOF` **hay que preguntarle al cliente si el equipo está
enchufado y si hay luz** -- es lo único que separa las dos causas, y es
justamente lo que no se puede medir desde la OLT. Solo si confirma que tiene
corriente y el equipo sigue caído, ahí sí es la fibra.

El costo es la latencia: `get_onu_full_status_info` tarda
~10s (medido: 9.9s), swich el proveedor lo autoriza explícitamente para
"investigating a real-time issue reported by a user" -- que es exactamente
este caso -- pero prohíbe usarlo en polling o en bulk.

`full_status_json` (la forma estructurada, no el texto plano de
`full_status_info`) es limpia y anidada por sección
(`"Optical status"`, `"ONU details"`, `"History"`, ...) -- se parsea con
claves de diccionario, sin regex.

## Operaciones de CATV — existen, y como encontrarlas cuando el sondeo falla

Documentadas por el proveedor (coleccion oficial, 15/08/2026). **Ninguna
ejecutada todavia** — las de POST escriben sobre el equipo de un cliente:

| Metodo | Endpoint | |
|---|---|---|
| `GET` | `/api/onu/get_onus_catv_statuses` | Estados de CATV, admite `olt_id`, `board`, `port`, `zone` |
| `POST` | `/api/onu/enable_catv/{onu_external_id}` | Habilitar en una ONU |
| `POST` | `/api/onu/disable_catv/{onu_external_id}` | Deshabilitar en una ONU |
| `POST` | `/api/onu/bulk_enable_catv` | Hasta 50 ONUs por llamada |
| `POST` | `/api/onu/bulk_disable_catv` | Hasta 50 ONUs por llamada |

Con esto se puede automatizar el paso del manual 5.9 ("desactivar CATV,
activar de nuevo, reiniciar"), que hoy obliga a pasar el caso a una persona.

⚠️ **Como se llego, porque el metodo obvio MIENTE.** Primero se probaron rutas
candidatas con `GET` + serial imposible, esperando distinguir "no existe"
(405) de "existe" (400, llega a validar el id). Los seis candidatos dieron
405. **Conclusion equivocada**: el control lo desarmo -- `/api/onu/reboot/`,
que SI existe, tambien da 405 con `GET`, porque es POST-only. Un 405 solo
dice "esta ruta no responde a GET", que es cierto para cualquier endpoint de
escritura, exista o no.

Y la ruta adivinada (`enable_catv/{id}`) era la correcta desde el principio:
fallaba el sondeo, no el nombre.

**Lo que si funciona**: bajar la coleccion que respalda la documentacion, sin
tocar la instancia del cliente. La pagina es un Postman Documenter y trae el
id en un `<meta name="collectionId">`:

```python
# https://api.smartolt.com/ -> meta collectionId -> 2941216-14d7ad01-...
requests.get("https://api.smartolt.com/api/collections/2941216/71CXC8s").json()
```

Devuelve metodos, rutas y cuerpos de TODAS las operaciones. Mismo espiritu que
el truco del YAML de ReDoc en la skill de WispHub: la pagina se renderiza con
JS, pero los datos salen de un archivo que se puede pedir directo.

## CATV: el estado esta en 'catv', NO en 'ONU CATV port.Port State'

Verificado el 15/08/2026, y corrige una herramienta que ya se habia construido
mal sobre el campo equivocado:

| Estado real (`catv`) | `ONU CATV port.Port State` | `CATV Rx optical power` |
|---|---|---|
| `Enabled` | `up` | `-` (no reporta) |
| `Disabled` | **`up`** | `-70.00` o `-` |
| `Not supported by ONU-Type` | ausente (`None`) | `-` |

**`Port State` dice `up` tanto con CATV habilitada como DESHABILITADA** -- no
distingue, y ademas llega como `'up         -'`, con pinta de dos columnas de
una tabla de texto mal partida. Construir sobre el da un falso negativo del
peor tipo: al cliente que tiene la TV apagada en el equipo se le contesta que
"de nuestro lado sale bien" y se lo manda a revisar cables.

El campo bueno es **`catv`**, y esta en `get_onu_details/{sn}` -- que ademas
tarda **0,6 s** contra los ~10 s de `get_onu_full_status_info`. Tres valores:
`Enabled`, `Disabled`, `Not supported by ONU-Type`.

**Descartado el nivel optico de CATV para un veredicto**: `CATV Rx optical
power(dBm)` existe, pero de 7 ONUs sanas con CATV habilitada, las 7 devolvieron
`-`. Solo lo reportan algunos modelos, asi que un umbral sobre ese campo
aplicaria a una minoria. Ademas es OTRA longitud de onda (1550 nm, la
portadora de video) que la senal de datos (1490 nm), asi que el rango de
G-GO-04 no le corresponde.

**Reparto de modelos** (5.328 ONUs, ambas OLTs): los que traen `CATV` en el
nombre del modelo la soportan (`CDATA-CATV`, `EASY4-LINK-CATV`); `CDATA` pelado
no (0 de 359 habilitadas). En total: 4.019 `Enabled`, 582 `Disabled`, 365
`Not supported`. Esos 365 no pueden dar television por hardware -- si el plan
del cliente la incluye, es un equipo a cambiar, no un caso de soporte.

## El endpoint masivo — confirma el mismo patrón de filtro ignorado que WispHub

`get_all_onus_details` **sí filtra por `olt_id`** (verificado: sin filtro
5.328 ONUs, con `olt_id=3` solo 804, y las 804 tienen `olt_id: '3'` — filtro
real). **`pon_port` se IGNORA en silencio**: con `pon_port=14` la respuesta
trae puertos del 0 al 15 mezclados, no solo el 14.

Mismo método que ya cazó el `arp_ping` de WispHub — probar con un valor real
y contar cuántos de la respuesta lo cumplen, no confiar en que el nombre del
parámetro implica que funciona.

> **ACTUALIZADO 19/10/2026: `board` y `port` SÍ filtran**, junto con
> `olt_id` (ver la sección del 19/10 al final). Lo que se ignora es
> `pon_port`, que además ya viene con `Deprecation: true`. El párrafo de
> abajo quedó viejo: la regla del puerto se resuelve con una llamada filtrada
> y paginada.

**Consecuencia**: la regla del splitter (G-GO-11 — "si varias ONUs del mismo
puerto están caídas, es la troncal") **no se puede resolver con una llamada
filtrada**. Hace falta traer las ONUs de la OLT completa (cientos) y filtrar
por `board`+`port` en Python. Eso descarta hacerlo en vivo por conversación —
804 filas es pesado para un turno de chat, y llamar al masivo por cada
mensaje de "no tengo internet" violaría la guía del proveedor de cachear y no
repetir. Si se quiere esta regla, es un trabajo periódico con caché
(`Herramienta.cache_segundos` del plan), no una herramienta conversacional.

## Coordenadas GPS de una ONU — lectura y ESCRITURA (medido 10/11/2026)

SmartOLT **sí** deja escribir coordenadas, y el endpoint existe en la instancia
de Rapilink: `POST /api/onu/update_location_details/{onu_external_id}`, cuerpo de
**FORMULARIO**. Acepta nueve parámetros: `zone`, `odb`, `odb_port`, `name`,
`address_or_comment`, `contact`, `latitude`, `longitude`, `seal_number`.

Cómo se probó que la ruta existe SIN escribir nada — el 405 no sirve de
discriminador (ya lo dice la sección de CATV), el 400 sí:

    POST /api/onu/update_location_details/ZZZZ00000000  -> 400 specify_valid_field
    POST /api/onu/update_gps_coordinates/ZZZZ00000000   -> 405 "Unknown method"
    POST /api/onu/update_coordinates/ZZZZ00000000       -> 405 "Unknown method"

Una ruta que NO existe da 405 incluso con POST; la que existe da un 400 que
**nombra el parámetro**. **El identificador se valida PRIMERO**: con un id
imposible, `latitude=10.9`, `latitude=BASURA` y el cuerpo vacío devuelven los
tres el mismo `specify_valid_field`, así que el formato del campo no se puede
sondear sin una ONU real.

### ⚠️ UN CUERPO JSON SE IGNORA EN SILENCIO

Medido sobre `check_bulk_task_status` (endpoint de solo consulta, con un id
inexistente):

| Cuerpo | Resultado |
|---|---|
| `x-www-form-urlencoded` | `200` |
| `multipart/form-data` | `200` |
| **`application/json`** | **`400`, idéntico al de no mandar cuerpo** |

El motor manda `json=args` por defecto (`nucleo/herramientas/http.py`), así que
**toda herramienta de SmartOLT con cuerpo necesita `multipart: true`** — sin eso
SmartOLT no lee ni un parámetro. Vale para `update_location_details`,
`change_onu_type` y cualquier otra con body.

**Dos campos separados, string**: `latitude` y `longitude`. No existe ningún
campo combinado en los 86 de `get_onu_details` ni en los 3 del endpoint de GPS.
(Ojo: WispHub hace lo contrario — un solo campo `coordenadas` con `"lat,lon"`.
Quien escriba en los dos lados tiene que convertir.)

### La respuesta del detalle envuelve los 86 campos en `onu_details`

`GET /api/onu/get_onu_details/{sn}` devuelve `{onu_details: {...86...}, status,
response_code}`. Buscar el objeto por otros nombres (`onu`, `data`, `response`)
devuelve la envoltura de 3 claves y una lectura que parece vacía: pasó el
10/11/2026 y costó una pasada entera, porque el guardarraíl dijo «esta ONU no
tiene coordenada» cuando sí la tenía.

### Cómo se lee, y cómo se ve el VACÍO

`GET /api/onu/get_all_onus_gps_coordinates` devuelve
`unique_external_id`/`latitude`/`longitude` de **TODA** la flota (5.186 filas =
el total exacto de `get_all_onus_details`), **sin una sola PII**, en 0,4 s.
Distribución medida, idéntica en los dos endpoints:

| Valor | ONUs |
|---|---|
| `null` | 5.082 |
| `""` (cadena vacía) | 94 (todas autorizadas entre 2021-04 y 2023-06) |
| coordenada real | **10** (0,19 %, todas desde 2024-11) |

**Nunca `0` ni `"0,0"`.** Pero hay DOS formas de vacío, así que la condición «no
tiene coordenada» es `v is None or str(v).strip() == ""`: un chequeo que solo
mire `None` deja 94 ONUs del lado equivocado.

### ESCRITURA PARCIAL: aplica y NO pisa (medido en vivo)

Escritura real autorizada por el usuario sobre la ONU del servicio de prueba
5832, cruzada antes contra WispHub por `sn_onu` para no tocar la ONU de otro
cliente:

    POST update_location_details/HWTCA6FB5263   latitude=<ultimo decimal movido>
                                                longitude=<igual>   -> 200
    GET get_onu_details/HWTCA6FB5263  -> latitude quedo en el valor nuevo
                                         UNICO campo que cambio de los 86
                                         zone_name, name, onu_type_name, vlan intactos
    POST ... latitude=<original>  -> restaurado y verificado

**Mandar solo `latitude`+`longitude` es seguro**: no vacía `zone`, `name`,
`address` ni `odb`. Eso importaba porque en la flota hay 1.353 ONUs con
`address` y 2.237 con `odb_name` que un pisado se habría llevado.

⚠️ **POR QUÉ EL VALOR TIENE QUE SER DISTINTO, y no el mismo.** La primera pasada
escribió el valor que la ONU YA tenía y midió «0 campos cambiaron». Parece la
respuesta y no lo es: con un valor idéntico, «nada cambió» es exactamente lo que
se vería si la API hubiera IGNORADO la llamada — y el 200 no desempata, porque
está medido arriba que SmartOLT devuelve 200 de eco ante un cuerpo que no leyó.
Una prueba que no distingue «funcionó» de «no hizo nada» no prueba nada. Mover
el último decimal (misma ubicación, ~1 cm) separa las dos preguntas: que APLICÓ
se ve en el campo, y que NO PISÓ se ve en el diff.

**NUNCA mandar `seal_number`.** El proveedor documenta que si ese campo falla
devuelve 500 y «the other location details of the same request may already be
saved»: el endpoint **no es atómico**, y ese es el parámetro que lo rompe. Un
error de este endpoint se trata como posible aplicación parcial.

### El filtro `zone` FALLA ABIERTO — el proveedor documenta un 400 que no ocurre

En `get_all_onus_gps_coordinates`, método del valor imposible:

    ?olt_id=99999        -> 400 "OLT with ID 99999 was not found." (olt_not_found)
    ?zone=NO_EXISTE      -> 200 con las 5.186 ONUs   <-- SE IGNORA
    ?zone=CACARAMOA 2    -> 200 con 10, las mismas que get_all_onus_details ubica ahi

`zone` se aplica con un nombre válido y devuelve la flota ENTERA con uno
inválido. La doc oficial afirma «it returns a 400 when no Zone was found for the
provided zone name»: es falso. Un nombre mal escrito produce «todas las ONUs»
presentado como «las de esa zona». Nunca pasar un valor de texto libre: validar
antes contra `get_zones`. `olt_id` sí valida.

### Qué entra al catálogo, y qué no

- **Lectura:** `get_onu_details/{sn_onu}` con lista blanca **solo**
  `latitude`+`longitude`. El registro trae `name` y `address` del cliente, y
  además `password`: todo lo demás se queda afuera.
- **Escritura:** `update_location_details`, `multipart: true`, `irreversible`
  → solo por `frontera.critica()`. Los dos argumentos van **calculados desde
  código** (la ubicación del técnico), nunca propuestos por el modelo, y la
  herramienta **no expone** los otros siete parámetros: `name`,
  `address_or_comment` y `contact` son PII y `zone`/`odb`/`odb_port` son
  inventario de red.
- **No entra** `get_all_onus_gps_coordinates` como herramienta conversacional:
  5 llamadas/hora y 5.186 filas. Sirve como trabajo periódico con caché.

## `reboot` ejecutado en vivo (14/08/2026) — contrato confirmado, y el tiempo de recuperación medido

Probado contra la ONU de prueba (`CDTC505AE4AB`, descripción "PRUEBA", la
misma del modo OMCI), con autorización explícita del usuario y en un
equipo que no es de un cliente real:

```
POST /api/onu/reboot/CDTC505AE4AB
-> HTTP 200, 0.56s: {"status": true, "response": "Device reboot command sent"}
```

Contrato confirmado tal cual lo documentaba el proveedor: responde rápido
porque solo confirma que el comando se mandó, no que la ONU ya reinició.

### Dos "tiempos de recuperación" distintos — no confundirlos

Se midieron los DOS, en reinicios separados, y dan numeros muy distintos
porque miden cosas distintas:

| Que se midio | Como | Resultado |
|---|---|---|
| `onu_status` de SmartOLT vuelve a `"Online"` | `last_status_change` tras el reinicio | **~5 min 53 s** |
| El equipo responde ping real (via WispHub, `arp_ping=false`) | Ping cada 5s hasta 3 de 3 exitosos, con timestamps propios | **~73 s** |

La diferencia es real, no ruido de medicion: `onu_status`/`last_status_change`
refleja cuando la OLT termina el re-registro GPON completo (sincronizacion
optica, reaplicar el perfil de servicio) -- un proceso mas lento y mas
completo. El **ping responde mucho antes**, en cuanto el equipo tiene
conectividad IP basica, que es lo que de verdad le importa al cliente
("¿ya tengo internet?").

**Para el texto que le promete algo al cliente, usar el numero del ping
(~1-2 minutos), no el de `onu_status` (~6 minutos)** -- prometer 6 minutos
cuando en la practica vuelve a andar en 1 hace que el asistente parezca
mas lento e inseguro de lo que es en realidad. Sigue siendo un solo dato
por metodo, no una distribucion -- sirve de referencia de orden de
magnitud, no de garantia exacta.

Señal despues del reinicio: `-19.95 / -21.37 dBm`, `"Very good"` --
practicamente identica a antes (`-19.95 / -21.49 dBm`), el equipo volvio
sano en ambos reinicios probados.

**Hallazgo de infraestructura, no de la integracion**: la ficha de
WispHub de esta ONU de prueba (id_servicio 6555, "PRUEBA TEMPORAL", estado
GRATIS -- no aparece en busquedas por `estado=activo`) tenia
`interfaz_lan='ether2'` cargado, un valor que **no correspondia a esta
ONU** y hacia fallar CUALQUIER ping (con o sin `arp_ping`) con
`"input does not match any value of interface"`. El panel web de SmartOLT/
WispHub, dejando el campo "Interface" en blanco, si pingeaba bien -- la
diferencia es que la interfaz vacia SI se omite, una interfaz con un
valor incorrecto NO se ignora aunque el valor este mal. Se corrigio
vaciando `interfaz_lan` en esa ficha puntual. **Implicacion para produccion**:
un cliente real con un `interfaz_lan` incorrecto (no vacio, sino con un
valor que no le corresponde) rompe `ping_cliente` de la misma forma, y el
sintoma seria identico a "el equipo no responde" -- vale la pena tenerlo
presente si alguna vez un ping falla de forma sospechosamente consistente
para UN cliente puntual.

## `get_onu_router_hosts` — el 400 no es del serial ni del modo: es TR-069 (24/09/2026)

Medido en vivo el 24/09/2026 contra la instancia de Rapilink, a raíz de que
`consultar_dispositivos_conectados` fallara **3 de 3** en la batería de flujos
mientras `consultar_estado_ont`, `consultar_senal_ont` y `ping_cliente`
respondían bien para la misma ONU.

**La precondición dura es `tr069` de `get_onu_details`, no el modo del equipo.**

```
GET /api/onu/get_onu_router_hosts/HWTCA6FB5263   (ONU de laboratorio, mode: "Routing")
-> HTTP 400 {"status": false,
             "error": "Invalid parameters: TR069 profile disabled",
             "error_code": "tr069_unable_to_process_command"}
```

Los tres fallos posibles, distinguibles por `error_code` + texto:

| Respuesta | Qué pasó | Qué hacer |
|---|---|---|
| `400` · `TR069 profile disabled` · `tr069_unable_to_process_command` | La ONU tiene `tr069: "Disabled"`. **No hay nada que reintentar**: es configuración del equipo en la OLT, no un problema transitorio | Ni siquiera llamar: leer `tr069` antes |
| `400` · `The ONU is not responding to TR-069 ACS requests` · `tr069_unable_to_process_command` | TR-069 habilitado, pero el equipo no contesta al ACS | **NO es "no hay equipos conectados"**, es "no pude mirar". Determinista, no ruido: 3 de 4 ONUs habilitadas, idéntico en 3 corridas seguidas |
| `400` · `Please specify a valid ONU external ID` · `specify_valid_field` | Se mandó la forma corta de un serial cuyo `unique_external_id` es el hexadecimal | Es el caso de `reintentar_identificador_como: {sn_onu: gpon_hex}` — con la forma hex el mismo equipo pasa a devolver el error de TR-069, o sea que el identificador ya no estorba |

**Cobertura real, contada sobre las 5.061 ONUs de `get_all_onus_details`
(ambas OLTs, 24/09/2026):**

| `tr069` × `mode` | ONUs |
|---|---|
| `Disabled` + `Routing` | 5.051 |
| `Disabled` + `Bridging` | 6 |
| **`Enabled` + `Routing`** | **4** |

Y de esas 4 (las únicas con `tr069_profile: "SmartOLT"`, todas de tipos
`*-4-ANTENAS`, con pinta de equipos de prueba):

```
3 de 4 -> 400 "The ONU is not responding to TR-069 ACS requests"
1 de 4 -> 200 {"response": {"hostlist": []}}      <- lista VACIA
```

Repetido 3 veces seguidas con separación de segundos: mismo resultado, ONU por
ONU. **Hoy no hay en Rapilink una sola ONU que devuelva un equipo conectado.**

⚠️ **La trampa de la lista vacía.** El único `200` devuelve `hostlist: []`, y
"lista vacía con la ONT en línea" se interpreta como *no hay nada conectado, el
router del cliente está apagado*. No se midió nunca un `hostlist` poblado, así
que **no está verificado que un vacío signifique ausencia de equipos** y no
"el ACS todavía no tiene inventario de este equipo". Es la misma clase de falla
que el filtro ignorado: no da error, da una respuesta confiadamente falsa.

**Lo que quedó descartado, con evidencia** (no por argumento):

- *No es el modo del equipo.* La ONU que falla está en `mode: "Routing"`, y las
  2 ONUs en `Bridging` que se probaron devuelven el **mismo** error de TR-069,
  no uno de modo. El nombre `router_hosts` no implica "modo router".
- *No es el serial ni el formato del identificador.* Mismo serial, mismo
  endpoint: `get_onu_details` y `get_onu_status` responden `200`. Y el serial
  imposible da un error **distinto** (`specify_valid_field`), o sea que el
  endpoint valida el identificador y llegó a pasar esa etapa.
- *No es auth ni transitorio.* Misma `X-Token` que el resto de las llamadas del
  mismo script; 14 ONUs con `tr069: "Disabled"` (Routing y Bridging) dieron
  `TR069 profile disabled` 14 de 14.

**Cómo debería usarse**: `get_onu_details/{sn}` (0,6–1,2 s) trae `tr069` y
`tr069_profile` — con eso se sabe *antes* de llamar si el endpoint puede
responder. Una herramienta que no mira esa precondición falla para el 99,92%
de los clientes, y el modelo recibe un `HTTPError 400` crudo que no le dice
por qué.

## Historial: de ESTADO sí, de SEÑAL no — verificado en vivo (13/10/2026)

Tres endpoints que esta skill no listaba. Se sondearon contra la instancia real
de Rapilink con la ONU de prueba (`CDTC505AE4AB`, descripción "PRUEBA"), con
autorización explícita del usuario y **solo GET**.

El inventario salió de un **OpenAPI 3.0.3 con 120 endpoints** que el proveedor
publica en `https://www.smartolt.com/openapi.json` — machine-readable, y mejor
que el truco del `collectionId` de Postman. Barrido sobre los 120 buscando
`histor|graph|series|trend|dBm`: aparecen solo estos tres.

| Endpoint | Devuelve | ¿Sirve para «la señal viene empeorando»? |
|---|---|---|
| `/api/onu/get_onu_status_history/{sn}` | JSON con segundos por estado | No es señal, pero es lo más cercano útil |
| `/api/onu/get_onu_signal_graph/{sn}/{tipo}` | **un PNG** | **NO** — ver abajo |
| `/api/onu/get_onu_traffic_graph/{sn}/{tipo}` | **un PNG** | No aplica (tráfico) |

### ⚠️ `online_percent` NO cuenta el tiempo que SmartOLT no sabe

**El hallazgo más importante de este sondeo, y no estaba en la documentación
del proveedor.** Medido sobre 30 días reales de la ONU de prueba:

```
summary.online_percent : 99.99          <- "estuvo perfecto"
summary.known_seconds  : 771.108        <- 8,9 dias
seconds.unknown        : 1.879.558      <- 21,7 dias SIN DATOS
seconds.online         : 771.039
interruptions          : 1
```

De 30 días, SmartOLT tenía datos de **9**. El porcentaje se calcula sobre
`known_seconds`, no sobre el período pedido — así que un equipo del que no se
sabe casi nada reporta **99,99 % online**, con cara de medición.

**Nunca usar `online_percent` sin mirar `seconds.unknown` al lado.** Un
`unknown` alto es «no sé», no «estuvo bien», y es justo la clase de respuesta
confiadamente falsa que el método del valor imposible existe para cazar. Si una
regla de código decide algo con este número, tiene que exigir que
`known_seconds` cubra una fracción razonable del período — o declararse sin
dato, que es lo honesto.

### `get_onu_status_history` — lo que sí se puede prometer

Verificado en vivo, con sus números:

| Prueba | Resultado |
|---|---|
| Sin `from`/`to` | HTTP 200, **694 ms**, últimas 24 h, `detail: "transitions"` |
| Rango real de 30 días | HTTP 200, **512 ms**, `detail: "daily"`, **31 filas** en `days[]` |
| Valor imposible `from=2000-01-01&to=2000-01-02` | **HTTP 400** `invalid_date_range` — **el filtro SE RESPETA**, no lo ignora en silencio |
| Serial imposible `ZZZZ00000000` | **HTTP 400** `specify_valid_field` — valida el identificador |

- `from`/`to` como `YYYY-MM-DD`, juntos, hasta **365 días** atrás. El propio
  error lo dice: *"Use from and to together as YYYY-MM-DD, from not after to,
  within the last 365 days."*
- `detail: "transitions"` cuando el período arranca en los últimos 7 días
  (`periods[]`, cada estado con `from`/`to`/`seconds`/`cause`); `detail: "daily"`
  cuando arranca antes (`days[]`, segundos por estado por día).
- `summary.seconds` reparte en `online|los|power_fail|offline|login|unknown`,
  más `interruptions` (cuántas veces pasó de Online a otro estado).
  `periods[].cause` es `olt_reboot` o `null`.
- **Es ~15 veces más rápido que `get_onu_full_status_info`** (694 ms contra los
  ~10 s medidos en agosto): el contrato dice que sale de la base de SmartOLT y
  no manda comandos a la OLT. Medido, no supuesto.
- `timezone` **viene en la respuesta** (`America/Bogota` en esta cuenta) y hay
  que leerlo, no asumirlo — misma trampa de `-05:00` vs UTC que ya costó una
  conclusión equivocada el 15/08/2026.

### El gráfico de señal existe y aun así no sirve para diagnosticar

`get_onu_signal_graph/{sn}/{hourly|daily|weekly|monthly|yearly}` devolvió
**HTTP 200, `image/png`, 9.223 bytes**. O sea: SmartOLT **sí guarda la serie
temporal de la señal** —por algo puede dibujar un gráfico anual— pero la expone
**únicamente como imagen renderizada**. No hay endpoint que devuelva los puntos
en números; se recorrieron los 120 del OpenAPI.

⚠️ **Trampa medida**: con un `graph_type` inventado devuelve
**HTTP 200, `image/png`, 0 bytes**. Un éxito aparente con el cuerpo vacío —
quien chequee solo el código de estado concluye que funcionó.

Por qué NO entra al catálogo del asistente, y son dos razones independientes:

1. **Leerlo exigiría visión**, o sea un tercero nuevo. CLAUDE.md §5: la
   autorización de tratamiento que firma el cliente **nombra al proveedor del
   modelo**, y un servicio de visión no está cubierto. Se resuelve antes, no
   después.
2. **Pedirle a un modelo que estime una pendiente mirando un dibujo es lo que
   PRD §12.5 prohíbe** ("el modelo compone, el código calcula"). Un vistazo
   sobre un PNG no es una medición, y erraría con el mismo tono seguro con el
   que acertaría.

Para lo que sí sirve: **mostrárselo a una persona** en la pantalla de un
colaborador, igual que el link al panel de SmartOLT que esta skill ya documenta.
Es material de interfaz, no de herramienta.

### Un 403 de SmartOLT NO prueba que una ruta exista

Medido el 13/10/2026 contra la instancia real, **sin** credencial: la
autenticación se evalúa ANTES del enrutamiento. Nueve rutas distintas —incluida
`get_onus_by_pon_port`, que esta skill ya probó que **no existe**, y dos nombres
inventados (`get_onu_signal_history`, `get_onu_signal_series`)— devolvieron
todas, byte por byte, el mismo:

```
HTTP 403  {"status":false,"error":"Invalid API key "}
```

Es el hermano de la trampa del 405 que ya está documentada arriba: **sondear sin
clave no distingue nada**. Para saber si una ruta existe hace falta una clave
válida, o el OpenAPI del proveedor.

## Estados por puerto, `fields` y tipos de ONU — verificado en vivo el 19/10/2026

Con el script de solo lectura del verificador (50 GET), corrido por el
usuario en el motor local. Método del valor imposible en cada filtro; el
puerto de prueba fue el más poblado (olt 3, placa 2, puerto 11, 118 ONU).

**`get_onus_statuses`** (5.103 filas sin filtro, ~0,9 s, 1,5 MB):

| Parámetro | Resultado |
|---|---|
| `olt_id` | Filtra. Inexistente → **400** `olt_not_found` |
| `olt_id` + `board` | Filtra. Placa 99 → 0 filas |
| `olt_id` + `board` + `port` | Filtra (118, todas del puerto, ~0,1 s, 36 KB). Puerto 99 → 0 filas |
| `board` + `port` sin `olt_id` | **400** `specify_olt_id` |
| `zone` | **Se ignora**: con una zona inexistente devuelve todas |
| `status_changed_after` | Filtra (futuro → 0). Basura → **400** |

- Estados, literales exactos: `Online`, `Offline`, `LOS`, `Power fail`
  (19/10: 4.445 / 204 / 65 / 389).
- `last_status_change`: `"AAAA-MM-DD HH:MM:SS.ffffff"`, **sin zona horaria**;
  vacío en 46 de 5.103. Para comparar caídas, compararlo contra otra hora del
  MISMO proveedor (`Last down time` de la ONU), no contra la del servidor.
- ⚠️ **Cada fila trae `name`, `address`, `contact` y `sn`**: es PII y el
  serial. No usarla para contar vecinos; ver `fields` abajo.

**`get_all_onus_details` paginado** (no consume el cupo de 15/h del export):

- `olt_id` + `board` + `port` filtran (118, puerto 99 → 0).
- `status` filtra: `los` → 64 en la olt 3, `pwrfail` → 370. Un valor
  inventado da **400** con la lista válida:
  `online|pwrfail|los|offline|disabled|unknown`.
- **`fields=` devuelve SOLO los campos pedidos**:
  `fields=status,last_status_change,onu_type_name,board,port` → esas cinco
  claves y nada más. Es la forma de contar las ONU en LOS de un puerto, con
  su hora, sin traer un solo dato de cliente.
- `onu_type_id` filtra (inexistente → 0).
- **Confirmado el 19/10/2026 con la forma exacta que usa el motor**
  (`olt_id=3`, `status=los`, `fields=status,last_status_change,sn`,
  `page=1`, `page_size=5`; una llamada, corrida por el usuario): HTTP 200,
  5 filas, cada una con **solo** `last_status_change`, `sn` y `status`, y el
  serial en las 5. `page_size` se respeta. La respuesta trae arriba
  `onus`, `page`, `page_size`, `response_code`, `status`, `total_items` (62)
  y `total_pages` (13): es la clave con la que el motor pide las páginas
  siguientes (`diagnostico_servicio._vecinos_en_los`).

**`get_onus_signals`**: `olt_id` + `board` + `port` filtran (118, puerto 99 → 0).
Clasificación: `Very good`, `Warning`, `Critical`, `-`.

**Tipos de ONU** (`/api/system/get_onu_types`, 22 tipos; conteo por
`onu_type_id` el 19/10): `CDATA-CATV` 1.093, `ONU-CDATA-4-ANTENAS` 1.065,
`ONU-LATIC-4-ANTENAS` 556, `ONU-C-DATA-4-ANTENAS-29-12-2025` 504,
`EASY4-LINK-CATV` 446, `E4L-H6201WA-30-04-2025` 306, **`CDATA` 261**
(wifi=1, catv=0), y el resto por debajo de 250. `get_onu_details` trae
`onu_type_name`, `onu_type_id` y `catv`. El campo `wifi` de un tipo es una
cantidad de puertos, **no dice la banda**: que un tipo sea de una sola banda
es un dato de la empresa (ver SPEC/objetivos/supervisor-aplica-las-correcciones.md).

## La API cambió en octubre 2026 — lo que se midió el 10/11/2026

La documentación se reescribió ("Updated October 2026": eventos en tiempo real,
`async=1`, bulk de hasta 10.000, historial de estado, MACs). El OpenAPI pasó a
**131 rutas** más un `x-webhooks`. Se midió con `cli/medir_smartolt_octubre.py`
(solo GET, 13 llamadas, la clave sale del entorno y no se imprime):

| Qué | Resultado medido |
|---|---|
| Cupo | `X-RateLimit-Limit: 1000`, quedaban 866 al empezar (producción ya había gastado 134 en la hora) |
| `page_size=200` | **HTTP 200 y se recorta a 100 sin avisar** (`page_size` devuelto = 100). El máximo documentado es 1–100 |
| `get_outage_pons` | Trae siempre `sections`, `stale`, `total_pons`, `unreachable_olts`. Aparece `alert_kind: "full_outage"` **dentro de la sección `partial_los`**: el tipo que usa el aviso sale de la sección, no del `alert_kind` |
| `get_event_stream?events=pon.outage_started` | **HTTP 200 con `url` y `expires_in: 900`**: la clave de Rapilink sirve para eventos (la doc dice que solo las "client API keys" pueden). La URL lleva un token: no se loguea |
| `administrative_status=disabled` | 2 ONUs en la OLT 3, 0 en la 4. Filtra sin `Deprecation`. `get_onu_details` trae `administrative_status` |
| `get_olts_uptime_and_env_temperature` | OLT 3: `power_state` y `voltage` en `null` (no reporta); OLT 4: `normal`, 53,22 V |
| `search_by_mac` | Con la `mac_cpe` de WispHub (formato `aa:bb:cc:dd:ee:ff`) de un cliente con serial: **1 coincidencia, su ONU, 3,6 s**. MAC imposible: 0 coincidencias, `verified: true`. Precisión sobre 10 clientes con serial conocido, de cinco tramos distintos de la base: **10 de 10 la ONU correcta**. Solo ve equipos encendidos (busca en la tabla de la OLT). Ese día faltaba el serial en **392 de 4.199** activos (no los 1.299 de agosto) |
| `get_onu_status_history` | 0,3 s, `timezone` en la respuesta. Períodos: `{status, from, to, seconds, cause}` con `status` en `online, offline, power_fail, los` (visto el 10/11) y `cause` `null`. **Una ONU en LOS dio 400 con la forma corta del serial y 200 con la hexadecimal** |

Lo que la doc dice y NO se midió todavía (hipótesis): que `enable_catv` sin
`async` puede devolver `queued: true` (aceptada, no hecha) y 409 `onu_busy`;
que `get_all_onus_details` sin paginar tiene un cupo propio de **15 por hora
que bloquea**; que más de 15 llamadas por segundo bloquea **todas** 10 s; el
formato del 429 (`violation_type`, `retry_after`, `Retry-After`); que los
eventos `onu.*` traen `name`, `address` y `contact` sin forma de excluirlos
(los `pon.*` y `olt.*` no); el webhook (Standard Webhooks, secreto `whsec_`,
reintentos hasta 5 días y después se apaga).

Lo que cambió en Dexter por esto: ver PRD §8.19.

## Autorizar una ONU nueva — lo que se midió el 26/11/2026 (SOLO GET, 20 llamadas)

Para «Activar ONU» desde la app de campo. El contrato salió del OpenAPI
público (`https://www.smartolt.com/openapi.json`, 137 rutas — la página
`api.smartolt.com` lo referencia), que es la hipótesis; esto es lo medido:

| Qué | Resultado medido |
|---|---|
| `GET /api/onu/unconfigured_onus_for_olt/{olt_id}` | 200. Filas con `pon_type`, `board`, `port`, `onu`, `sn`, `onu_type_name`, `onu_type_id`, `olt_id`, `is_disabled`, `actions` (`['authorize']`), `first_seen_at`, `last_seen_at`, `external_id`, `pon_description`. Ese día: 2 esperando en la OLT 3, 0 en la 4 |
| `?sn=` en esa ruta | **Filtra** (CONTAINS según la doc): un serial imposible → 200 y 0 filas, en las dos OLT |
| `GET /api/onu/get_authorization_presets?olt_id=` | 200 y `{"authorization_presets": []}` en las dos: **Rapilink no usa presets**, así que autorizar exige mandar cada dato |
| `GET /api/system/get_zones` | 60 zonas: son barrios/sectores, no los «CORTE 15/30» de WispHub |
| `GET /api/system/get_odbs[/{zona}]` | 4.522 cajas; **1.052 nombres repetidos entre zonas** («CTO 1», «CTO 2»…): el número de caja solo no dice la zona |
| `GET /api/olt/get_vlans/{olt}` | OLT 3: 7 (300 `CLIENTES_SERVIDOR1`, 301 `CLIENTES_SERVIDOR2`, 302, 27 PBX, 10, 20 TR069, 200). OLT 4: 20, sin descripción |
| Autorizaciones de la última semana (últimas páginas de `get_all_onus_details`) | OLT 3: 60 → VLAN 300 en 50 y 301 en 10; zona SIEMPRE; caja, dirección y `onu_external_id` NUNCA; nombre del cliente en mayúsculas. OLT 4: 22 → VLAN 302 en 21. `onu_mode` y perfiles de velocidad sin poner; `wan_mode` = «Setup via ONU webpage» |
| `sort=authorization_date&order=desc` en `get_all_onus_details` | **Se ignora en silencio**: la página 1 trae las de 2021. Lo reciente está en las ÚLTIMAS páginas |

`POST /api/onu/authorize_onu` (form-urlencoded; obligatorios `olt_id`,
`pon_type`, `sn`; con `board` y `port` se configura en el acto y tarda
«decenas de segundos») **NO se llamó**: es una escritura que da servicio. Ver
SPEC/objetivos/agente-de-campo-para-instalaciones.md → «Activar ONU».

### La primera autorización REAL — 26/11/2026 (permiso explícito del usuario, UNA ONU de prueba)

Prueba vigilada: OLT 3, placa 3, puerto 15, una FD714GS1-R850 de prueba,
autorizada desde la app (orden OT-18) y borrada después por el usuario en
SmartOLT. El entorno local seguía con `SIN_EFECTOS_EXTERNOS`; salió solo esta
herramienta (`EFECTOS_EXTERNOS_PERMITIDOS`, ver `nucleo/seguridad/entorno.py`).

| Qué | Medido |
|---|---|
| `authorize_onu` **sin** `onu_mode` | **400** `{"status":false,"error":"Invalid parameters: Allowed values for ONU mode are 'Routing', 'Bridging'"}`. **Obligatorio**, aunque el OpenAPI solo exige `olt_id`, `pon_type` y `sn`: la documentación era la hipótesis, otra vez |
| Con `onu_mode=Routing` más `olt_id`, `pon_type`, `sn`, `board`, `port`, `onu_type`, `zone` (el NOMBRE), `vlan`, `name` | 200, y la lectura de confirmación la vio autorizada enseguida |
| Modo de lo que autoriza Rapilink (`get_all_onus_details?authorized_after=2026-11-12&fields=mode,onu_type_name`, solo esos campos) | **112 de 112 en `Routing`** (108 en la OLT 3, 4 en la 4) |
| `onu_type_name` de la fila de `unconfigured_onus` (`FD714GS1-R850`) | Es uno de los 22 tipos de la cuenta (`get_onu_types`): sirve tal cual como `onu_type`. Ojo: las autorizadas a mano suelen llevar un tipo propio de la empresa (`ONU-CDATA-4-ANTENAS`) |
| La forma de un 400 | JSON con `status: false`, `error` (texto con el motivo) y a veces `error_code` (`specify_valid_field`) |
| `get_onu_details/{x}` | Pide el **external ID**. Con una ONU que ya no existe → 400 «Please specify a valid ONU external ID». Autorizada SIN `onu_external_id`, se leyó por su serial: **inferido** que SmartOLT usa el SN como external ID por defecto (la ficha no se leyó antes de que la borraran) |
| Una ONU borrada en SmartOLT | Vuelve a `unconfigured_onus`, en el mismo lugar |
| La ONU recién conectada | A las 15:38 no estaba en `unconfigured_onus` y 23 s después sí: SmartOLT tarda en verla. La app ahora vuelve a buscar sola |

## Perfiles de velocidad — medido el 27/11/2026 (SOLO GET, ~10 llamadas)

Para ponerle a la ONU el ancho de banda del plan al autorizarla (el usuario:
«en SmartOLT también hay que ponerle el ancho de banda de descarga y carga»).

| Qué | Medido |
|---|---|
| `GET /api/system/get_speed_profiles` | 200, `{"response": [...], "response_code", "status"}`: 39 perfiles `{id, name, direction, speed, type}`. **Sin datos de clientes** |
| `speed` | En **kbps**, como texto: `PLAN_100MB` = `"112640"`, `PLAN_200MB_SV` = `"219136"`. `Unlimited` = `"0"` |
| `direction` / `type` | `download` / `upload`; `internet` / `iptv`. Hay un `Unlimited` de cada clase: **filtrar por `type`**, o el de TV aparece como perfil de internet |
| Asimetría | `PLAN_500MB` y `PLAN_700MB` existen **solo de bajada**; `PLAN_250MB` **solo de subida**; no hay subida de 350. Bajada y subida se eligen por separado, nunca «el mismo nombre en los dos» |
| El perfil de cada ONU en `get_all_onus_details` | **No viene**: solo `iptv_download_speed`/`iptv_upload_speed` (nulos en las 109 autorizadas desde el 13/11). El de internet de una ONU sale de `get_onu_speed_profiles/{external_id}` (OpenAPI, no probado) |
| `authorize_onu` (OpenAPI) | Acepta `download_speed_profile_name` y `upload_speed_profile_name`. `custom_profile` **no** es el de velocidad («the default speed profiles will be used»). **No probado en vivo todavía** |
| La velocidad de cada plan, del lado de WispHub | `GET /api/plan-internet/queue/{id}/` trae `bajada` y `subida`: «700M», «215040k» (unidades k/M de MikroTik) |

**VERIFICADO EN VIVO el 27/11/2026 (OT-502, ONU de prueba, con permiso del
usuario):** `authorize_onu` con `download_speed_profile_name=PLAN_500MB` y
`upload_speed_profile_name=PLAN_250MB` los APLICA. Leído después con
`GET /api/onu/get_onu_speed_profiles/{external_id}` (el SN sirvió de external
ID): 200, `{"status": true, ..., "download_speed_profile_name": "PLAN_500MB",
"upload_speed_profile_name": "PLAN_250MB"}`. Esa lectura solo trae los perfiles.

Qué hace Dexter con esto (PRD §8.49): la empresa elige por plan el perfil de
bajada y el de subida (sugerido: el más chico que alcanza la velocidad del
plan), y antes de autorizar el motor comprueba que el nombre exista en esa
lista **en ese sentido**. No se midió qué hace SmartOLT con un nombre que no
existe (¿400 o el perfil por defecto en silencio?): por eso se comprueba antes
y no se confía en que lo rechace.

## No verificado todavía (fuera del alcance del sondeo de hoy)

- Si hay dirección/contacto poblados en algún registro real (el que se leyó
  los traía vacíos) — para terminar de calibrar qué tan sensible es el campo.
- `get_running_config` y los endpoints de escritura del script de terceros
  (`update_onu_speed_profiles`, `update_main_vlan`, `move`) — no hicen falta
  para este alcance, no se sondearon.

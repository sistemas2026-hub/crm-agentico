# El censo de caja suma SmartOLT y las direcciones — diseño (03/12/2026)

## Por qué

El censo de caja llena (PRD §8.57, §8.58, §8.60, §8.61) ya dice, por cada
precinto que el técnico anota, de quién es en WispHub y si su puerto se puede
ocupar. Lo que **no** sabe es si los precintos anotados son de verdad de ESA
caja. El usuario (03/12/2026) pidió dos señales más:

> «que la IA compare si las direcciones tienen alguna similitud, y si podemos
> agregar el filtro de que consulte los clientes activos y suspendidos, los
> busque en SmartOLT encontrando similitud en el tablero y puerto, que también
> sirve para validar en caso de no encontrar precinto y se quieran registrar»

Y lo que pasa con un precinto que no aparece: **«que la oficina lo registre en
la ficha del cliente»**, a mano. Dexter no escribe en WispHub. Además, escribir
la ficha de otro cliente reemplaza la ficha entera (skill `wisphub-api`).

## Decisiones del usuario (no reabrir sin una medición nueva)

1. **Las direcciones se comparan ENTRE los clientes de la caja**, no contra la
   del cliente que se instala.
2. **SmartOLT se consulta solo para activos y suspendidos.** Un cancelado ya no
   tiene ONU en SmartOLT: «cancelado no va a salir».
3. **No cambia ningún veredicto.** Libre, ocupado, revisar y no_se_pudo se
   deciden como hoy (`nucleo/seguimiento/censo_de_caja.py::clasificar`). Lo
   nuevo es **evidencia**, para el técnico y para la oficina.
4. **Enfoque A** (elegido el 03/12/2026, «haz la mejor para el proyecto»):
   evidencia dentro de la misma consulta del censo, sin lista de candidatos.

## Objetivos

- **Detectar un precinto mal leído o de otra caja.** Si los activos de la caja
  están en un puerto PON y uno de ellos sale en otro, ese precinto
  probablemente está mal anotado o es de otra caja. Lo mismo si su dirección no
  se parece a ninguna de las demás.
- **Darle a la oficina dónde buscar** cuando un precinto no tiene cliente: el
  PON de la caja (OLT, tarjeta y puerto) y el nombre de la caja en SmartOLT.

## No objetivos

- Que Dexter escriba el precinto en la ficha de nadie.
- Una lista de candidatos para la oficina (enfoque B, descartado por ahora: el
  endpoint masivo tiene un tope de 15 consultas por hora, trae unas 800 filas y
  pondría nombres de clientes en pantalla). Queda como mejora posible.
- Que el modelo de lenguaje intervenga. **«La IA compare» lo hace el código**
  (CLAUDE.md §4: el modelo compone, el código calcula). Es comparación de
  texto, determinista y medible.

## Anti-objetivos (fallaría aunque funcionara)

- **Que una señal nueva cambie un veredicto**, en cualquier dirección.
- **Que una dirección, un nombre o un `sn_onu` salga del motor.** Al teléfono y
  a la oficina llegan etiquetas («coincide», «otro puerto», «no se parece»), el
  PON de la caja y el nombre de la caja en SmartOLT. Nunca el texto de una
  dirección.
- **Que una falla de SmartOLT rompa el censo.** Si SmartOLT no contesta, la
  evidencia queda «sin dato» y los veredictos salen igual que hoy.
- **Que un dato faltante se lea como sospechoso.** Sin `sn_onu` (el 32 % de los
  clientes) o sin dirección, la señal es «sin dato», nunca «no coincide».

## Lo que ya existe y se reusa

| Pieza | Dónde | Qué aporta |
|---|---|---|
| Búsqueda por precinto | herramienta con `busca_cliente_por_precinto` (en Rapilink, `buscar_cliente_por_precinto`, WispHub `/api/clientes/?usuario_cpe=`) | Cada fila es la **ficha completa**: trae `sn_onu` y `direccion` además de lo que ya se usa. **No hace falta otra consulta a WispHub** |
| Topología de una ONU | `consultar_topologia_ont` (SmartOLT `get_onu_details/{sn_onu}`, `extraer_de: onu_details`, con `reintentar_identificador_como: {sn_onu: gpon_hex}`) | `olt_id`, `board`, `port`, `odb_name`. Ya tiene el reintento en hexadecimal que necesitan 68 de 4.966 ONUs |
| El censo en el motor | `nucleo/seguimiento/censo_de_caja.py::censar` | Lee las filas de cada precinto; es donde se suma la evidencia |
| El censo en la plataforma | `django-crm/backend/campo/censo_de_caja.py` (`CensoDeCaja`, `LineaDeCenso`) | Guarda lo que devuelve el motor y arma lo que ve cada uno |
| La pantalla del técnico | `apps/tecnicos-mobile/lib/features/censo_de_caja/censo_de_caja.dart` | Muestra veredicto y motivo por precinto |

## Cómo se construye

### 1. Configuración (lo que varía por empresa, CLAUDE.md §3.3)

En `ParametrosDeBusquedaPorPrecinto` (`nucleo/config/schema.py`), dos nombres
de campo del proveedor, opcionales (vacío = esa señal no se calcula):

- `campo_sn_onu` — en Rapilink, `sn_onu`.
- `campo_direccion` — en Rapilink, `direccion`.

En `CensoDeCaja` (`schema.py`), una lista de estados, **sin valor por
defecto**: vacía = no se consulta SmartOLT (falla cerrado, mismo criterio que
`estados_que_liberan`):

- `estados_con_onu` — en Rapilink, `[Activo, Suspendido]`. Se compara con la
  misma normalización (`_llano`) que `estados_que_liberan`.

Y la herramienta de topología se encuentra **por su marca**, no por su nombre
(CLAUDE.md §3.1): un booleano nuevo en `Herramienta`, `lee_pon_de_onu`, puesto
en `consultar_topologia_ont`. Además, `parametros_de_pon`, con los nombres de
los campos de la respuesta: `campo_olt` (`olt_id`), `campo_tarjeta` (`board`),
`campo_puerto` (`port`), `campo_caja` (`odb_name`), y el nombre del argumento
que lleva el serial (`argumento_serial`: `sn_onu`). Validación: GET y
`solo_lectura`, como las otras marcas de lectura.

⚠️ **La config no se aplica sola** (CLAUDE.md §8). Después del deploy hay que
escribir estos campos en la base de producción con `editor._editar` (memoria:
editar, no cargar) y correr `diferencias_config.py` y `evaluar.py --humo --base`.
Sin ese paso el código está desplegado y no hace nada.

### 2. El motor (`nucleo/seguimiento/censo_de_caja.py`)

`censar` ya lee las filas de cada precinto. Se suma, **después** de calcular
cada veredicto y sin tocarlo:

**a) El PON de cada cliente activo o suspendido.** Por cada fila cuyo estado
está en `estados_con_onu` y que tiene `sn_onu`, una llamada a la herramienta
`lee_pon_de_onu`. Se guarda `(olt, tarjeta, puerto)` y el nombre de la caja.

- Cada `sn_onu` distinto se consulta **una sola vez** por censo.
- **Tope:** como mucho `MAXIMO_DE_CONSULTAS_ONU = 24` llamadas por censo. Las
  que pasen del tope quedan «sin dato». Con 1.000 consultas por hora
  compartidas con el resto del asistente, un censo no puede gastar 48.
- Error, 400 o falta de respuesta → «sin dato» para ese cliente, y se sigue.
- **Secuencial.** Calculo de 8 a 20 segundos en una caja típica. El censo ya
  corre en una tarea en segundo plano con 150 segundos de espera
  (`ESPERA_DEL_MOTOR`). Paralelizar queda a criterio de quien construya, con
  un máximo de 4 a la vez.

**b) El PON de la caja.** Es el `(olt, tarjeta, puerto)` que comparte **la
mayoría estricta** de los clientes con PON leído, siempre que sean **al menos
2**. Con empate, o con menos de 2, la caja queda «sin PON definido». El nombre
de la caja en SmartOLT es el más repetido entre los que están en ese PON
(puede venir vacío: no todas las ONUs lo tienen cargado).

**c) La señal de PON por precinto** (solo para precintos con algún cliente en
`estados_con_onu`):

- `coincide` — su PON es el de la caja.
- `otro_pon` — tiene PON leído y es distinto del de la caja.
- `sin_dato` — sin `sn_onu`, sin respuesta de SmartOLT, o la caja sin PON
  definido.
- Un precinto con varias filas (varios clientes) usa la peor: si alguna es
  `otro_pon`, el precinto es `otro_pon`.

**d) La señal de dirección por precinto.** Con código, sin el modelo:

- **Normalizar:** minúsculas, sin tildes, sin signos. Abreviaturas unificadas
  (`cra|kra|carrera|kr → cr`, `calle|cll|cl → cl`, `diagonal|dg → dg`,
  `transversal|tv|tr → tv`, `avenida|av → av`, `manzana|mz → mz`,
  `casa|cs → cs`, `barrio|br → br`). Se quitan las palabras de relleno
  (`no`, `numero`, `#`, `n°`).
- **Similitud entre dos direcciones:** Jaccard sobre el conjunto de palabras
  normalizadas.
- **Por cliente:** su similitud MÁXIMA contra cualquier otra dirección de la
  caja. Si es menor que `umbral_de_direccion` → `no_se_parece`; si no,
  `se_parece`. Se necesitan al menos 3 direcciones en la caja para decidir;
  con menos → `sin_dato`.
- **`umbral_de_direccion`** es configuración de `CensoDeCaja`, con 0,25 por
  defecto. **Ese número es una hipótesis**: hay que calibrarlo con cajas reales
  antes de darlo por bueno (ver «Medición pendiente»).
- Por precinto, la peor de sus filas, igual que el PON.

**e) La respuesta** de `censar` suma, sin quitar nada de lo que hoy devuelve:

```
{"disponible": true,
 "pon_de_la_caja": {"olt": "3", "tarjeta": "1", "puerto": "3", "caja": "CTO 56"} | null,
 "precintos": [{..., "pon": "coincide|otro_pon|sin_dato",
                     "direccion": "se_parece|no_se_parece|sin_dato"}]}
```

Las direcciones y los `sn_onu` se usan en memoria dentro de `censar` y no se
devuelven, no se registran en el log y no se guardan.

### 3. La plataforma (`django-crm/backend/campo/censo_de_caja.py`)

- `CensoDeCaja`: `pon_de_la_caja` (JSONField, nulo).
- `LineaDeCenso`: `pon` y `direccion` (CharField cortos, vacíos = el motor no
  los mandó).
- Migración nueva (Django; corre sola en el deploy).
- `consultar`: guarda lo nuevo. Un valor que no reconoce se guarda como
  `sin_dato`, con el mismo criterio que un veredicto desconocido.
- **Para el técnico**, por precinto, un **aviso** aparte del motivo:
  - `otro_pon` → «Este precinto figura en otro puerto de la OLT: revisa que
    esté bien leído.»
  - `no_se_parece` → «La dirección de ese cliente no se parece a las de esta
    caja: revisa que esté bien leído.»
  - Y por censo, una línea con el PON de la caja: «Puerto PON de la caja: OLT 3
    · tarjeta 1 · puerto 3 (CTO 56)».
- **Para la oficina**, lo mismo. Además, en un precinto `sin_cliente`: «Búscalo
  en OLT 3 · tarjeta 1 · puerto 3 (CTO 56): es el cliente de ese puerto que no
  tiene precinto cargado.»

### 4. La app

`censo_de_caja.dart` muestra el aviso debajo del motivo, en color de
precaución, y la línea del PON de la caja arriba de la lista. Sin lógica nueva:
lo decide el servidor. Hay que publicar una APK nueva.

## Medición pendiente (CLAUDE.md §10: medir antes de decidir)

El umbral de la dirección (0,25) y la regla «al menos 2 para definir el PON»
son hipótesis. Antes de dar la señal por buena:

- Un **comando de solo lectura**, que corre el usuario en el backend de
  producción, que tome N cajas reales (por `odb_name` de SmartOLT o por
  `password_cpe` de WispHub), calcule las dos señales y muestre **solo
  números**: cuántas cajas tienen PON definido, cuántos precintos dan
  `otro_pon` y cuántos `no_se_parece` con 0,20, 0,25 y 0,30. Ninguna dirección
  impresa.
- Si en cajas sanas `no_se_parece` sale en más del 10 % de los clientes, el
  umbral o la normalización están mal, y la señal de dirección no se muestra
  hasta corregirlo.

## Verificación (método de CLAUDE.md §6)

- **Motor:** pruebas sin red, con filas falsas y una herramienta falsa:
  - mayoría estricta, empate, menos de 2;
  - `otro_pon` por una sola fila;
  - SmartOLT caído → todo `sin_dato` y los **mismos veredictos que sin la
    función** (comparados uno por uno contra `clasificar`);
  - el tope de 24;
  - una dirección con 2 clientes → `sin_dato`;
  - normalización (`Cra 10 # 20-30` ≈ `carrera 10 no 20 30`);
  - **ninguna dirección ni `sn_onu` en la salida** (se busca el texto en el
    JSON).
- `py -3.13 tests/test_nucleo_sin_tenants.py` (toca `nucleo/`).
- **Plataforma:** contra PostgreSQL real: se guarda, se arma para cada rol, y
  un valor raro queda en `sin_dato`.
- **App:** widget con el aviso y la línea del PON.
- **Mutaciones sobre copias:** que una señal cambie un veredicto; quitar el
  tope; tratar `sin_dato` como `otro_pon`.
- **Agentes** (CLAUDE.md §11.2):
  - `verificador-de-api`: que `get_onu_details` devuelve `olt_id`, `board` y
    `port` con esos nombres, y que la ficha de WispHub trae `sn_onu` y
    `direccion` en el listado filtrado por `usuario_cpe`;
  - `revisor-de-pii`: direcciones y `sn_onu`;
  - `auditor-independiente` al cerrar.

## Decisiones tomadas después de la revisión del constructor (03/12/2026)

Las tomé yo; no son del usuario. Están para que las revise.

1. **La herramienta es una NUEVA, `leer_pon_de_onu`, y no se reusa ninguna.**
   Va en la config de Rapilink: `get_onu_details/{sn_onu}`, rol
   `administracion`, marca `lee_pon_de_onu`, con
   `reintentar_identificador_como: {sn_onu: gpon_hex}`. Entra en la regla
   «no son de ningún agente» (`schema.py` ~5791), igual que las marcas del alta.
   - Se descarta `consultar_topologia_ont`: la llama el modelo desde `soporte`,
     y un cambio del lado del agente rompería el censo.
   - Se descarta `leer_onu_autorizada`: sumarle el reintento cambiaría lo que
     hace «Activar ONU».
2. **Las direcciones de la caja son las de TODOS los clientes que aparecen por
   sus precintos, cancelados incluidos.** La casa de un cancelado no se mudó, y
   su dirección dice dónde estaba el servicio. La señal se calcula para **todos
   los precintos, también los `libre`**. Ese es el caso que más importa: un
   precinto mal leído que sale libre no tiene PON (está cancelado), así que la
   dirección es su única señal.
3. **La señal de dirección sale APAGADA y se mide con censos reales, no con un
   barrido de los 7.750 clientes.**
   - `umbral_de_direccion` es opcional y **sin valor por defecto**: vacío =
     no se muestra ningún aviso de dirección.
   - El motor igual calcula y devuelve, por precinto, la **similitud** (un
     número de 0 a 1, sin PII), y la plataforma la guarda en `LineaDeCenso`.
   - Un comando de solo lectura (`medir_direcciones_del_censo`) imprime la
     distribución de esos números en los censos reales: cuántos por debajo de
     0,20, 0,25 y 0,30, separando los precintos que **se usaron** (puerto
     confirmado en la calle, la caja «sana» de referencia) del resto.
   - Con eso el usuario elige el umbral, que se escribe desde la pantalla de
     configuración del censo. La señal de PON sí sale encendida desde el primer
     deploy: no tiene umbral.
   - Reemplaza la sección «Medición pendiente» de arriba en lo que diga
     distinto.
4. **Entran la pantalla web de la oficina y el editor de la configuración.**
   - `supervisor-noc/censos/+page.svelte` muestra el PON de la caja, los avisos
     y el «Búscalo en…» de un precinto sin cliente.
   - `editor.CENSO_DE_CAJA` y `/interno/censo/configuracion` suman
     `estados_con_onu` y `umbral_de_direccion`, editables desde esa pantalla
     (CLAUDE.md §3.3), con su prueba de vitest.
5. **La OLT se nombra por su nombre, no por su id.** `parametros_de_pon` suma
   `campo_nombre_olt` (`olt_name`), y el texto queda «OLT-RAPILINKSAS_X7 ·
   tarjeta 1 · puerto 3 (CTO 56)». La comparación entre clientes sigue usando
   `olt_id`, que no cambia de nombre.

## Lo que queda a criterio de quien construya

- Paralelizar las consultas a SmartOLT (máximo 4) o dejarlas secuenciales.
- El nombre exacto de las constantes y de los campos del modelo.
- Cómo se ve el aviso en la app, dentro del estilo del resto de la pantalla.

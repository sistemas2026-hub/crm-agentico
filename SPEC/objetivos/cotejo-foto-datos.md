# La foto coteja lo escrito: cédula, recibo y precinto — diseño (03/12/2026)

## Por qué

El técnico escribe en la casa del cliente datos que después viajan al contrato
y al proveedor: el número de documento, el nombre, la dirección y el precinto.
Un dígito mal tipeado no da error. Queda un contrato con una cédula que no es,
o un precinto en «Usuario Antena» que el próximo censo no encuentra. Pero el
técnico ya fotografía cada uno de esos datos. El usuario (03/12/2026):

> «cómo hacemos para que al momento de montar la foto corrija o rectifique que
> estén bien escritos los datos» … «y igual con el precinto» … «me refiero a
> cédula, recibo público y precinto»

El serial de la ONU queda fuera: ya se lee con el lector de códigos
(`apps/tecnicos-mobile/lib/core/acciones/lector_de_codigo.dart`), y el usuario
dijo que para eso «está bien».

## Decisiones del usuario (no reabrir sin una medición nueva)

1. **Qué se coteja con qué:**
   - la foto de la **cédula**, contra el número de documento, el nombre y el
     apellido del contrato;
   - la foto del **recibo público**, contra la **dirección** del contrato;
   - la foto del **precinto**, contra el dato «precinto del cliente».
2. **Enfoque A** (elegido el 03/12/2026): el texto de la foto se lee **en el
   teléfono**, sin internet y sin mandar la imagen a nadie, y el código compara.
3. **«A nombre de otra persona»** (04/12/2026): la cédula que se fotografía es
   la del **titular nuevo**, el que firma. El cotejo va contra lo que el
   técnico escribe para esa persona, y ahí es donde más sirve, porque esos
   datos se teclean desde cero.

## Objetivos

- Que el técnico vea **antes de irse de la casa**, al lado del dato, que lo que
  escribió no coincide con la foto, y lo pueda corregir con un toque cuando el
  sistema sabe qué dice la foto.
- Que funcione sin señal: la app trabaja offline.

## No objetivos

- **Corregir solo.** El sistema avisa y el técnico elige. Una lectura mala de
  una foto no puede pisar un dato bueno (es la misma regla que «Usar este
  puerto», PRD §8.61).
- **Frenar el trabajo.** Un aviso no bloquea confirmar el contrato ni cerrar la
  orden. Una foto que no se pudo leer dice «no se pudo leer, revísalo a mano» y
  nada más. (CLAUDE.md §4: crecer en alcance, no en autonomía. Y la regla del
  31/10 de `campo/inspeccion_visual.py`: una lectura automática pide atención,
  nunca niega.)
- **Registrar el resultado en el servidor.** La primera versión vive solo en el
  teléfono. Contar cuántas veces el técnico dejó su valor contra la foto sirve
  para afinar después, y se decide con uso real. *(Decisión mía, ver abajo.)*
- Leer el código de barras del reverso de la cédula. Trae más datos personales
  que los que se necesitan (fecha de nacimiento, RH), y su formato varía entre
  la cédula amarilla y la digital.
- El serial de la ONU (ver arriba).

## Anti-objetivos (lo que lo haría un fracaso aunque funcione)

- **Que el texto leído de una cédula salga del teléfono**: a un log, al
  servidor, a un tercero o a la telemetría. Solo existe en la memoria y en la
  base local de la app, igual que la foto misma.
- **Que avise de más.** Si salta en casi todas las fotos, el técnico aprende a
  ignorarlo y deja de servir. Cuando la foto es dudosa, la regla es callar
  («no se pudo leer»), no gritar.
- Que un aviso se lea como una acusación. El texto dice qué leyó la foto, no
  que el técnico se equivocó.

## Restricciones

- **Multi-empresa (CLAUDE.md §3.3).** Qué foto es la cédula, cuál es el recibo y
  cuál es el precinto **no se reconoce por el título**: lo marca cada empresa
  en el editor de plantillas, como ya se hace con `solo_en_la_plataforma` y
  `al_proveedor` (`django-crm/backend/campo/plantillas.py`).
- **Privacidad.** La foto de una cédula es de lo más sensible que maneja el
  sistema. La lectura corre en el propio equipo (Google ML Kit, reconocimiento
  de texto *on-device*): no suma un proveedor nuevo y no necesita resolver la
  autorización de tratamiento (CLAUDE.md §5).
- **La app es offline-first.** Sin red, el cotejo funciona igual.
- **Orden real del flujo.** Las fotos de cédula y recibo se toman en el
  formulario de la orden **antes** del contrato: el contrato exige que estén
  subidas (`campo/contrato.py`, «exigirlas antes de confirmar»). Por eso el
  aviso de documento, nombre y dirección vive en la **pantalla del contrato**
  (`features/contrato/contrato_screen.dart`), y el del precinto al lado de su
  dato en el formulario.

## Enfoques considerados

| | Qué es | Por qué sí / por qué no |
|---|---|---|
| **A — en el teléfono (ELEGIDO)** | El teléfono lee el texto de la foto al tomarla, y el código compara | Avisa en el momento, con el cliente al lado. Sin red, sin costo por foto y sin tercero nuevo. En contra: app nueva y algo más pesada, y una foto borrosa no se lee |
| B — en el servidor, con la IA que ya mira fotos (DeepSeek, `nucleo/canales/vision.py`) | El motor transcribe la foto y el código compara | Sin app nueva. Pero llega tarde, cuando la foto ya subió y el técnico quizás se fue. Tarda unos 8 s por foto y cuesta. Devuelve texto libre, porque el proveedor no puede devolver JSON (medido el 02/10/2026), y puede inventar un dígito. Además, la foto de la cédula sale a un tercero |
| C — los dos | A como primero y B de respaldo | Duplica el mecanismo para el caso raro de una foto que el teléfono no lee. Descartado hasta que una medición diga que ese caso pesa |

## El diseño

### 1. La marca en la plantilla

Cada foto (`evidencias[]`) puede llevar `cotejar` con uno de tres valores:

| `cotejar` | Contra qué dato | Dónde avisa |
|---|---|---|
| `documento` | `numero_documento`, `nombre` y `apellido` del contrato | Pantalla del contrato |
| `direccion` | `direccion` del contrato | Pantalla del contrato |
| `precinto` | el dato de la plantilla marcado `al_proveedor: precinto_del_cliente` | Al lado de ese dato, en el formulario |

- La valida `plantillas.py`, como `al_proveedor`: un valor fuera de esos tres es
  un error de plantilla. `documento` puede ir en **más de una** foto (la cédula
  por delante y por detrás: se junta el texto de las dos). `direccion` y
  `precinto` van en una sola foto cada una.
- `precinto` exige que la plantilla tenga un dato `precinto_del_cliente`. Sin
  ese dato no hay con qué comparar, y la plantilla no se publica.
- Se edita en `/supervisor-noc/plantillas` como un selector por foto:
  «Comparar con: — / Cédula del contrato / Dirección del contrato / Precinto
  del cliente».
- Sin marca, la foto no se lee: no se gasta nada en una foto que no coteja.

### 2. La lectura, en el teléfono

- Paquete `google_mlkit_text_recognition`, con el modelo de escritura latina,
  **on-device**.
- Corre cuando el técnico toma o elige una foto marcada. Si la foto ya estaba
  en el teléfono y la app se reinició, vuelve a correr cuando hace falta
  comparar.
- El texto leído queda **solo en el teléfono**: en memoria y, para no releer,
  en la base local junto a la evidencia. No viaja en la sincronización y no va
  a ningún log.
- Si la foto no está en este teléfono (la subió otro equipo), no se coteja y
  no se dice nada.

### 3. La comparación (código, no modelo)

Funciones puras en Dart, con pruebas. CLAUDE.md §4: el modelo no calcula, y acá
ni siquiera hay modelo.

- **Números (documento y precinto).**
  - Del texto leído se sacan las corridas de dígitos. Se juntan las que están
    partidas por puntos, comas o espacios: «1.098.765.432» da «1098765432».
  - Si la corrida escrita aparece tal cual → **coincide**.
  - Si no, se busca la corrida más parecida de largo parecido. Si difiere en
    pocos dígitos → **no coincide**, y la foto propone ese número.
  - Si la foto no tiene ninguna corrida plausible → **no se pudo leer**.
  - En el precinto, el cero de adelante cuenta: «0514» no es «514», igual que
    en el censo.
- **Nombre.** Cada palabra del nombre y del apellido, sin tildes y en
  mayúsculas, tiene que aparecer en la foto. Las que faltan se nombran. No se
  propone una corrección: leer un nombre por foto es menos confiable que leer
  números.
- **Dirección.** Se normaliza: «Cra», «Kr» y «Carrera» son lo mismo, «No» y «#»
  también, como hace `nucleo/seguimiento/direcciones.py`. Después se mira qué
  parte de las palabras escritas aparece en el texto del recibo. Por debajo de
  un umbral → **no coincide**. No se propone corrección: un recibo tiene
  varias direcciones (la de la empresa, la del pago).

### 4. Lo que ve el técnico

En el contrato, debajo del dato:

```
Documento  1098765423
  ⚠ La cédula dice 1098765432   [Usar el de la foto]  [Dejar el mío]

Nombre  JUAN PEREZ
  ⚠ En la cédula no aparece «PEREZ»: revísalo

Dirección  CALLE 10 # 5-20
  ✓ Coincide con el recibo
```

En el formulario, debajo del precinto: lo mismo.

- **«Usar el de la foto»** reemplaza el valor, y solo existe cuando el código
  propone un número.
- **«Dejar el mío»** esconde el aviso para ese valor. Si el valor cambia, el
  aviso vuelve a evaluarse.
- **«No se pudo leer la foto: revísalo a mano»** sale cuando la foto no se pudo
  leer o no tiene nada parecido. Es gris, no amarillo.

### 5. Casos borde, resueltos en la revisión del constructor

- **Cuando la empresa no firma en el proveedor.** El servidor exige las fotos
  antes del contrato solo con `firma_en_el_proveedor` (`campo/contrato.py`). En
  el otro modo se coteja **solo si la foto ya está en el teléfono** al abrir el
  contrato o al editar el dato, y si no, no se dice nada. La regla de
  confirmación del servidor no se toca.
- **Corregir el documento con la foto choca con un aviso que ya existe.** Hoy la
  pantalla dice «Este no es el documento de la solicitud…» y empuja hacia
  «A nombre de otra persona». Si el valor actual es el que propuso la foto, ese
  aviso se reemplaza por **«Corregido con la foto de la cédula»**. El servidor
  sigue marcando `documento_cambiado` para la oficina, y es cierto: cambió
  respecto de la solicitud. No hace falta un campo nuevo.
- **NIT, pasaporte o un número con letras:** no se cotejan. Se coteja solo
  cuando el tipo de documento es una cédula y el número es solo dígitos.

## Lo que queda al constructor

- La medida exacta de «pocos dígitos» y el umbral de dirección. Arrancar
  conservador: es preferible callar que gritar (anti-objetivos). Dejarlos como
  constantes con su motivo, y anotar en la ficha que se afinan con uso.
- Si el texto leído se guarda en la base local o solo en memoria.
- El tamaño que suma el paquete al APK. Medirlo y decirlo.

## Decisiones mías, para que el usuario las revise

1. **La primera versión no registra nada en el servidor.** Si después hace
   falta saber cuántas veces el técnico dejó su valor contra la foto, se
   agrega un veredicto sin el texto leído.
2. **El nombre y la dirección no proponen corrección**, solo avisan. El número
   de documento y el precinto sí.
3. **Una foto sin marca no se lee**, aunque su título diga «cédula».

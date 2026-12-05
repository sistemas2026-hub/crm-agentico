# Dexter — cerebro del proyecto

Plataforma de agentes de IA para ISPs (multi-tenant), primer despliegue: **Rapilink**. Atiende a los clientes por WhatsApp, responde a los colaboradores y coordina la operación de campo, consultando y actuando sobre WispHub, SmartOLT y el CRM. En producción.

**Para qué existe: reemplazar la mano de obra humana del ISP en el mayor porcentaje posible.** Una persona solo aprueba lo crítico —lo que puede dañar a la empresa— y atiende lo que el sistema todavía no sabe resolver. Lo decidió el dueño del producto (PRD §1, §2, §8.18); ver §4.

Este archivo es el **punto de entrada único** de toda sesión, humana o IA. No contiene el detalle: dice qué invariantes no se rompen, qué se verifica antes de dar algo por bueno, y a qué documento ir para cada cosa.

---

## §1 · Jerarquía de autoridad

Se lee de arriba hacia abajo. **Cuando dos documentos se contradicen, gana el de más arriba** — y corregir al de abajo es parte del trabajo, no una tarea aparte.

| # | Documento | Manda sobre | Cuándo leerlo |
|---|---|---|---|
| 1 | **Este archivo** | La jerarquía misma, las reglas de trabajo, qué se verifica | Siempre, primero |
| 2 | [SPEC/DEXTER_CONTRATOS_GLOBALES.md](SPEC/DEXTER_CONTRATOS_GLOBALES.md) | Invariantes congelados (entrega, relevo, persistencia, método) | Siempre. Cambiarlos exige decisión explícita registrada, nunca una sesión que los reinterprete |
| 3 | [SPEC/DEXTER_ESTADO_ACTUAL.md](SPEC/DEXTER_ESTADO_ACTUAL.md) | Dónde estamos hoy: rama base, qué está cerrado, qué falta | Al empezar. Gana sobre cualquier conversación o recuerdo |
| 4 | [PRD.md](PRD.md) | **Qué** se construye y **por qué**: producto, requisitos, decisiones y su motivo | Antes de proponer o hacer cualquier cambio |
| 5 | [ARQUITECTURA.md](ARQUITECTURA.md) | **Cómo** se organiza el código y la regla núcleo/tenant | Antes de proponer o hacer cualquier cambio |
| 6 | [DESPLIEGUE.md](DESPLIEGUE.md) | Servidor, despliegue, base de datos | Antes de tocar cualquiera de los tres. Su sección **Diagnóstico** se consulta *antes* de depurar un fallo: varios de esos errores señalan a la causa equivocada |
| 7 | [SPEC/CONTRATO_RELEVO_IA_HUMANO.md](SPEC/CONTRATO_RELEVO_IA_HUMANO.md) | El relevo IA ↔ humano: estados, transiciones, invariantes | Al tocar la bandeja, el escalamiento o el control de una conversación |
| 8 | `.claude/skills/{wisphub,smartolt,bottlecrm}-api` | Lo ya verificado en vivo de cada API externa | Antes de usar un filtro, endpoint o parámetro nuevo |

Los 4, 5 y 6 cambian seguido y son fuente de verdad, no un resumen de este archivo: **leerlos del disco en cada sesión**, no asumir que siguen igual. Si `git log -5 -- PRD.md ARQUITECTURA.md` muestra commits que no reconocés, son de otro colaborador: revisalos antes de tocar nada relacionado.

Los demás documentos de [SPEC/](SPEC/) (checkpoints, auditorías, hallazgos) y los `M06-*` de la raíz son **historia con evidencia**: se consultan cuando hacen falta, no mandan.

---

## §2 · Mapa

Cuatro zonas en un solo repositorio. Detalle en [ARQUITECTURA.md](ARQUITECTURA.md).

```
nucleo/            EL MOTOR — Python 3.13 · Flask + gunicorn · genérico, nunca conoce un cliente
  canales/         entrada HTTP, webhook de WhatsApp, el turno
  modelo/          cliente LLM y el bucle de tool calling
  config/          schema (validación) · fuente (carga) · editor (escritura desde la interfaz)
  seguridad/       listas blancas · frontera · techo · interruptor · aprobación ·
                   idempotencia · redacción · guardia de salida · verificación
  relevo/          IA ↔ humano: control, transiciones, efectos externos, reconciliador
  seguimiento/     escalamiento · agendamiento · importación · verificación de acción
  persistencia/ recuperacion/ herramientas/ habilidades/ programador/ ingesta/
  observabilidad/ conectores/ facturacion/          (15 subpaquetes + reloj.py)

tenants/           DATOS por empresa, sin código. Semilla de alta; la fuente de verdad es la base
django-crm/        LA PLATAFORMA — BottleCRM vendorizado (Django+DRF+Celery) + SvelteKit
apps/tecnicos-mobile/   App de campo (Flutter, con operación offline)
supabase/          Migraciones SQL con ledger propio (checksum, lock, control de huecos)
cli/ tests/ evaluacion/ corpus/ conectores/
```

**Archivos que exigen cuidado extra** — concentran demasiado y cualquier cambio ahí tiene superficie de conflicto alta:

| Archivo | Líneas |
|---|---|
| [nucleo/canales/api.py](nucleo/canales/api.py) | 9.091 |
| [nucleo/persistencia/db.py](nucleo/persistencia/db.py) | 4.625 |
| [nucleo/modelo/motor.py](nucleo/modelo/motor.py) | 4.153 |
| [nucleo/config/schema.py](nucleo/config/schema.py) | 3.577 |

---

## §3 · Las reglas de arquitectura

### 3.1 `nucleo/` es el motor; `tenants/` es configuración

`nucleo/` = genérico, **nunca** conoce un cliente. `tenants/` = configuración por empresa, **sin código**. Dar de alta un ISP es: fila en la tabla, archivo en la carpeta, cargar sus documentos. **Cero cambios en `nucleo/`.**

Si al escribir código en el núcleo aparece la necesidad de distinguir un cliente, no se resuelve con un `if`: significa que **falta un campo en la configuración**.

```
py -3.13 tests/test_nucleo_sin_tenants.py
```

Caza slugs, ramas por tenant y URLs de servicios concretos — también dentro de cadenas, que es donde se esconderían. Cuando falla **no se agrega una excepción**: se mueve el comportamiento a la configuración.

### 3.2 La base manda; el YAML es semilla

El motor lee `asistente.tenant_config` (JSONB, versionado), no el archivo. `tenants/<slug>.config.yaml` es la semilla inicial. Dos caminos escriben esa tabla —[cli/cargar_config.py](cli/cargar_config.py) y [nucleo/config/editor.py](nucleo/config/editor.py)— y los dos validan contra el mismo `TenantConfig`.

Consecuencia que ya costó tiempo: **lo que el repo declara no es lo que está desplegado**. Ver §6.

### 3.3 Esto es SaaS multi-tenant: diseñar para muchas empresas

Rapilink es el primer despliegue, no el único. Un dato que varía por empresa —el subdominio de una API externa, un ID de cuenta, cualquier config que no es igual para todo el mundo— se modela como **configuración editable desde la interfaz y persistida por tenant**: nunca un valor fijo en código, ni en un YAML que solo un desarrollador sabe editar.

*"Hoy solo hay un tenant"* no es excusa: la próxima empresa que se conecte no debería necesitar una sesión de código para algo que ya se resolvió una vez. El patrón ya construido: `TenantConfig.variables_tenant` + `Herramienta.base_url_ref` — mismo espíritu que `auth_ref` para secretos, pero para datos que no son secretos y aun así varían.

Esto nace de una corrección directa de un colaborador después de que se declarara el subdominio de SmartOLT como fijo *"porque hoy solo hay un tenant y cambiarlo es más trabajo"*. No repetir ese razonamiento — tampoco para priorizar: **ninguna métrica de una empresa decide si algo se construye.** Puede ordenar prioridades; no puede descartar una función que otra empresa necesita.

### 3.4 Una pantalla se pinta al instante; lo pesado llega detrás (01/12/2026)

Programación tardaba 15–18 s en cada visita y Despacho 8–10 s. No era el cálculo: eran **1.155 consultas** a una base que está lejos del servidor (~18 ms por viaje); 764 eran la misma pregunta —el calendario laboral— repetida una vez por orden. Después de aplicar lo de abajo: 85 consultas, la pantalla aparece en menos de 1 s y volver a ella es instantáneo. Toda pantalla nueva, y toda pantalla que "se siente lenta", sigue estas reglas; el pedido del dueño del producto es una interfaz fluida siempre, no solo en Programación.

**Medir antes de suponer.** La primera vez que se tocó Programación se culpó a SmartOLT y no era eso. En producción: el tiempo hasta el primer byte de `__data.json` de la ruta (desde la consola del navegador) y el de cada ruta `vivo`. En la preproducción local: **contar las consultas** (`settings.DEBUG = True` + `len(connection.queries)`, o `connection.execute_wrapper` con la pila para saber qué función las lanza; scripts de ejemplo en la memoria del 01/12/2026). Lo que pesa es *cuántas veces* se le pregunta a la base, no cuánto tarda cada una. Ojo: la preproducción puede traer código que producción no tiene; verificar con `git log` qué corre en cada lado antes de comparar.

**Backend: ninguna consulta dentro de un bucle por fila.** Tres patrones ya construidos, para copiar y no reinventar:
- *Traer el lote de una vez y pasarlo:* `campo.cuadrillas.con_destinatarios(qs)` (las jornadas con todo lo que `destinatarios` lee), `campo.services.salud_seguimiento.precargar(ordenes)`, `campo.services.inventario.saldos_de(ubicacion)` / `inventario_operacion.reservados_de`. La forma es siempre la misma: la función de a una sigue funcionando sin precarga, y con precarga no vuelve a la base.
- *Lo que todas las filas necesitan igual, una vez por petición:* `business_hours.calendar.CalendarioPorPedido` (middleware + `contextvars`; no es un caché con vencimiento: muere con la petición y las señales lo vacían si la misma petición cambia el dato). Fuera de una petición (Celery, el ciclo de la madrugada) usar el argumento `calendario=` de `operaciones.sla.plazo_de`, como hace `campo.reparto.clave_de_reparto`.
- *No rearmar lo que ya se calculó para otra cosa:* el material del día llamaba a `dia_publicado.del_dia` entero para sumar prioridades; lo que necesita son `jornadas_y_ordenes` + `por_jornada_de`.
- La cuenta queda **fijada en una prueba** (`django_assert_num_queries`, `campo/tests/test_programacion_lee_poco.py`; `business_hours/tests/test_calendario_por_pedido.py`) y, si se cambia una lectura, se comprueba que la respuesta sea la misma (la precarga "dice lo mismo que leer de a una": `test_salud_del_seguimiento.py::test_zz`).

**Frontend (SvelteKit): el `load` espera solo lo que hace falta para dibujar el marco.** Permisos, el día, la configuración. Todo lo que sale a otro sistema (SmartOLT, el motor) o es pesado viaja como **promesa de primer nivel** desde el `load` y se dibuja cuando llega: `perfiles` y `loDelDia` en `routes/(app)/supervisor-noc/programacion/+page.server.js`. Siempre con plazo (`AbortSignal.timeout`, `PLAZO_PERFILES_MS`): sin él, un sistema externo colgado deja la pantalla "cargando" para siempre. Las lecturas que casi nunca cambian se guardan unos minutos en el servidor que las pide (`activar_onu._perfiles_de_la_pantalla`, 10 min por empresa, solo lo que se leyó bien).

**Al volver, se ve al instante lo último que se vio.** `$lib/supervisor/dia-visto.js`: en memoria mientras la aplicación siga abierta, con la hora en que se leyó —que es la que la pantalla dice—, un aviso discreto de «Actualizando…» hasta que llega lo fresco, y **un error nunca reemplaza lo que había**. No va en `localStorage`: lo del día trae nombres y direcciones de clientes. Los sondeos ("en vivo") salen de a uno (si el anterior no volvió, el siguiente no sale) y solo con la pestaña visible.

**Lo que no se hace.** Un caché con vencimiento sobre una decisión (los motivos del reparto, una validación): mostraría algo viejo justo después de que alguien actuó. Subir workers antes de contar consultas: el backend ya atiende 12 peticiones a la vez (`GUNICORN_WORKERS` × `GUNICORN_THREADS`) y la cola no era la causa. Y decir "ya está rápido" sin medirlo en producción después del despliegue.

---

## §4 · Principios técnicos

- **El modelo compone, el código calcula** (PRD §12.5). Ninguna consulta agregada le pide al modelo sumar, contar o promediar. Python calcula; el modelo traduce lenguaje a parámetros y redacta. Si una implementación depende de que el modelo sume, está mal planteada.
- **Seguridad en código, nunca solo en el prompt** (PRD §7.4). El prompt es guía; el código es la garantía. Todo fail-closed: una herramienta sin lista blanca no devuelve nada, y olvidar fijar el tenant devuelve cero filas, no todas.
- **El objetivo es reemplazar la mano de obra humana lo más posible: autónomo por defecto, una persona solo en lo crítico** (PRD §1, §2 y §8.18, decidido por el dueño del producto el 02/11/2026). Los agentes hacen el trabajo; una persona aprueba solo las acciones **críticas** —las que pueden dañar a la empresa: mueven dinero, dejan a un cliente sin servicio de forma que no se recupera sola o le dan uno que no paga, afectan a muchos clientes a la vez, borran o exponen datos, o comprometen a la empresa con un tercero (la lista cerrada está en PRD §2)—. Todo lo demás lo hace el agente sin pedir permiso, y una acción no crítica que pide aprobación es un **pendiente**, no una precaución. Lo crítico se suelta solo por la autonomía ganada (cuatro condiciones, PRD §2). **La persona sale, la garantía no**: el criterio afilado sigue siendo **"¿sigue habiendo validación en código antes de que la acción tenga efecto?"** — quitar una aprobación nunca quita la validación en código. *No le respondas al dueño que el sistema "a propósito no actúa con libertad": así se razonaba hasta el 30/10 ("no crecer en autonomía") y hasta el 02/11 ("autonomía ganada" para todo), y el dueño lo corrigió las dos veces.*
- **Dónde se decide qué hace solo cada agente** (02/11/2026). Por agente, en **`/agentes`** (columna `rol` de `asistente.autonomia_ganada`, que falla cerrado; nunca en `tenant_config`); quién usa una herramienta lo dice `puede_consultar`, no `roles_permitidos`. Las tareas del Supervisor NOC, en **Supervisor NOC → Ajustes**. Y por encima de todo, cinco llaves de operación que tienen que estar abiertas para que algo salga solo: el interruptor y el techo (`cli/autonomia.py`), la etapa `AUTONOMIA_2_ACTIVA` en el entorno del motor, B-7 cerrado, y la autorización de cada herramienta (`cli/autorizar_herramienta.py`, desde la PC del operador: el motor no puede asumir `autonomia_operador`). Hasta el 02/11 estuvieron cerradas en producción sin que nadie lo notara (PRD §8.18). Si algo "no sale solo", mirar esas cinco antes que el código.
- **La documentación de una API externa es una hipótesis**, nunca una fuente de verdad. Antes de usar un filtro nuevo, cargar la skill correspondiente y verificar con el método del valor imposible. Ya aparecieron huecos en las tres direcciones: campos obligatorios sin documentar, campos documentados que el serializer no valida, y formatos de fecha del ejemplo oficial que la API rechaza.
- **Un reintento solo sirve en la capa donde puede entrar información nueva.** La redacción final corre a propósito sin catálogo: pedirle tres veces que reescriba devuelve tres veces la misma frase (medido byte a byte, 09/09/2026). El reintento va en el bucle del agente, donde el modelo todavía puede llamar una herramienta. Una guarda que solo sabe *rechazar* texto no puede crear el dato que nadie fue a buscar.

---

## §5 · Seguridad y privacidad

**Tres capas sobre los datos**, cada una agregada cuando la anterior demostró no alcanzar:

1. **Listas blancas por rol y herramienta** — qué campos llegan al modelo. Fail-closed, alcanza objetos anidados y las tres formas de respuesta (objeto, lista, paginado).
2. **Redacción por patrón** ([nucleo/seguridad/redaccion.py](nucleo/seguridad/redaccion.py)) — la lista blanca controla *qué campos* pasan, no *qué contiene* cada campo. De 300 tickets reales, 136 traían un documento embebido en la descripción. Al agregar un campo a una lista blanca, preguntarse si es texto libre; si lo es, va también a `campos_texto_libre`.
3. **Guardia de salida** ([nucleo/seguridad/salida.py](nucleo/seguridad/salida.py)) — las dos anteriores protegen la *entrada* al modelo; ninguna mira el *texto* que el modelo redacta antes de llegar al cliente.

**La frontera de autorización**, para toda acción que produce un efecto ([nucleo/seguridad/frontera.py](nucleo/seguridad/frontera.py), detalle en `M06-A`/`M06-B`/`M06-C`). Ocho pasos, en este orden:

```
tenant → kill switch → techo de autonomía → autorización granular →
aprobación persistida y atada → auditoría → permiso → idempotencia → último metro
```

Cada paso **acota, nunca autoriza**: pasarlo no exime de los siguientes. Las herramientas `irreversible` (`registrar_pago`, `reiniciar_ont`, `activar_catv`, `cambiar_tipo_onu`, `agregar_promesa_pago`) salen **solo** por `frontera.critica()`; llegando al ejecutor por cualquier otro camino, no salen.

**Privacidad, no negociable:**

- **Nunca leer `.env`.** Ya pasó: 14 secretos quedaron en transcripciones. Enmascarar toda salida.
- Las respuestas crudas de la API de WispHub **no se persisten** (traen contraseñas, GPS, cédula). La auditoría (`tool_calls`) guarda solo metadatos: qué se consultó, quién y cuándo — nunca qué decía la respuesta.
- El log del motor no lleva datos de cliente: todo pasa por [nucleo/observabilidad/registro.py](nucleo/observabilidad/registro.py) — evento de texto fijo, campos redactados, excepciones por tipo y `archivo:línea`, nunca `str(e)`. A una persona se la nombra con `ref_sesion()` (HMAC), que sirve para buscar en el log y **nunca** como clave, identidad ni permiso.
- El payload crudo de Meta va al log y no se persiste ni se muestra. `autor_nombre` no va a logs, trazas, excepciones ni telemetría.
- DeepSeek está aprobado para todos los roles, incluida PII, por la autorización de tratamiento que firma el cliente (Ley 1581 art. 26) — ver PRD RNF-01 antes de cuestionar por qué datos de cliente salen a una API externa. **Esa autorización nombra al proveedor del modelo**: cualquier tercero nuevo (monitoreo, visión, transcripción) exige resolver eso antes de activarse. Ver [OBSERVABILIDAD_Y_PRIVACIDAD.md](OBSERVABILIDAD_Y_PRIVACIDAD.md).
- `BYPASSRLS` no es solo del service role: `postgres` y `motor_user` también lo tienen. El aislamiento real lo da `set local role app_backend` + `set local app.current_tenant`, ambos `local`.

---

## §6 · Cómo se verifica

**Tabla de disparadores.** Lo que tocaste decide qué corre — no el criterio del momento.

| Si tocaste… | Corré | Tarda |
|---|---|---|
| cualquier cosa en `nucleo/` | `py -3.13 tests/test_nucleo_sin_tenants.py` | segundos |
| prompt, catálogo de herramientas o modelo | `py -3.13 cli/evaluar.py rapilink` | ~23 min |
| lo mismo, con prisa o en verificación de humo | `py -3.13 cli/evaluar.py rapilink --humo` | ~3 min |
| **después de aplicar config a producción** | `py -3.13 cli/diferencias_config.py rapilink` **y** `py -3.13 cli/evaluar.py rapilink --humo --base` | seg. + 3 min |
| el editor de agentes | `py -3.13 tests/test_editor_config.py` | segundos |
| llamadas al modelo | `py -3.13 tests/test_timeouts_modelo.py` | segundos |
| persistencia | las pruebas contra **PostgreSQL real**, nunca solo en memoria |  |
| comparar modelos | `py -3.13 cli/banco_pruebas.py` |  |
| descubrir endpoints de WispHub (solo lectura) | `py -3.13 cli/sondear_api.py` |  |
| el interruptor de autonomía | `py -3.13 cli/autonomia.py rapilink` |  |

**Un instrumento solo mide el camino que recorre, y el disparador de arriba no lo dice.** `cli/evaluar.py` llama `motor.responder()` y replica *parte* de `atender_turno`: **no pasa por la posposición de una escalada, ni por el reencauzamiento, ni por nada que viva en el turno** (medido el 26/09/2026: `grep -c "por_que_posponer|_aplicar_posposicion|intento_antes_de_escalar|nota_pendiente" cli/evaluar.py` = **0**). Ese día se corrieron los 88 casos para validar un cambio en la nota que el motor le inyecta al modelo dentro del turno, y el set no podía verlo. Entonces:

| Qué cambió | Qué lo mide | Qué es |
|---|---|---|
| Una decisión en **código** dentro del turno | una prueba de `tests/` que invoque esa función | **guarda**: corre sin modelo, y sirve si mata la mutación que la rompe |
| La **conducta del modelo** dentro del turno | `cli/bateria_flujos.py` (pasa por `atender_turno`) | instrumento, no guarda: pide el modelo, tiene varianza y no corre en CI |
| La **conducta del modelo** en `responder()` | `cli/evaluar.py` | instrumento, y es el que **no alcanza** el camino del turno |

Y un porcentaje de los casos dorados **no se lee solo**: sin `SMARTOLT_API_KEY`, `BOTTLECRM_API_TOKEN` o el RAG, cadenas enteras fallan aguas arriba. La misma corrida sobre lo desplegado, en el mismo entorno, es el único control que separa una regresión del ruido — 70/88 contra 69/88, con divergentes en direcciones opuestas, es varianza.

**Los casos dorados** (`evaluacion/<slug>.casos.yaml`) corren contra el motor **real** y afirman sobre la **traza** —qué herramientas se llamaron, a qué área se derivó, si hubo errores, qué no puede aparecer en la respuesta— nunca sobre la redacción: el modelo dice lo mismo de diez formas y un test que exige una frase exacta falla por lo que no importa.

Nacen de una lección cara (14/08/2026): tres bugs estuvieron rotos horas —una herramienta devolviendo un *error* donde debía haber un dato, un veredicto que no se calculaba, una precondición imposible de cumplir— y **ninguno se veía leyendo la respuesta**. Los tres se ven en la traza. Abrir el simulador a mano no los detecta. Cuando algo falle en producción, agregarlo al set con lo que *debería* haber pasado.

**`--base` no es opcional después de aplicar config**: sin él el corredor lee el YAML, que es justo el lado donde el dato sí estaba. Entre el 08 y el 09/09/2026, de 19 arreglos, **cuatro no eran bugs de lógica**: eran el repo declarando algo que producción no tenía. Ninguna prueba unitaria podía verlos. `diferencias_config.py` reporta la *dirección* de cada diferencia: "solo la base lo tiene" es normal (es la fuente de verdad); "el repo lo declara y la base no" es la que rompe.

### El método

```
afirmar sobre el EFECTO, nunca sobre la presencia del mecanismo
una prueba que dice que algo EXISTE no prueba que funcione
verificar antes de afirmar; distinguir VERIFICADO de INFERIDO
nunca declarar que un test pasó si no se ejecutó
PARSEA ≠ IMPORTA ≠ FUNCIONA
"no detectado por chequeo estático" ≠ "no hay diferencias"
```

El mismo día, tres pruebas estaban en verde con el síntoma vivo. Una afirmaba `deriva_a` y `usa` pero no que la respuesta no fuera una promesa; otra usaba la frase que sí funciona en vez de la que falla; la tercera afirmaba que una variable *existiera*, y **sobrevivió intacta a una inversión completa de la conducta**.

**Toda función nueva necesita al menos una prueba que atraviese la cadena real**,
no solo el servicio. El camino completo es
`móvil/frontend → server action → API → servicio → base → load → pantalla`, y
cualquiera de esos saltos puede perder o renombrar un dato con el backend en verde.

Ya se cobró dos veces el mismo día (29/09/2026): `requiere_noc` viajaba bien desde
el backend —con su prueba pasando— y la capa servidor del frontend lo dejaba caer,
así que la bandeja del NOC quedaba vacía para siempre; y la línea de tiempo leía
`estado_nuevo` mientras `transiciones.py` escribe `nuevo_estado`, con la prueba en
verde porque *fabricaba* el evento con la clave equivocada en vez de ejecutar una
transición. **Ninguna prueba de backend podía ver ninguno de los dos.**

Corolario operativo: **código construido no es código que corre**. El reloj de tareas colgaba de un bloque `__main__` que gunicorn nunca ejecuta, y la reconciliación estaba probada y sin llamador. Ninguno dio error, log ni alerta. Al terminar algo, comprobar que *se ejecuta en la topología real*, no solo que existe.

---

## §7 · Reglas de desarrollo y git

- **Push a `fix/integracion-wisphub` = DEPLOY A PRODUCCIÓN.** Autodeploy. Decirlo con esa palabra antes de hacerlo, aunque la sesión haya empezado con "no deploy".
- **Un solo dueño de producción.** Solo una sesión pushea; las demás entregan hashes. El estado de git se mide con `fetch` antes de afirmarlo, nunca de memoria.
- **Stage por rutas explícitas.** Prohibidos `git add .`, `git add -A`, `commit -a` y también `git add SPEC/`: un directorio entero es el mismo gesto que un `add .`, basta con que haya quedado un archivo ajeno adentro. Verificar siempre con `git diff --cached --name-only` antes de commitear.
- **No amend.** No mocks productivos. No conectarse a producción para obtener capturas.
- **El sistema es uno solo.** No dividir el trabajo en "lo mío" y "lo del colaborador": si algo está mal, se arregla, sin preguntar de quién es el archivo.
- Los mensajes de commit van en español y dicen **el efecto**, no el mecanismo — como los que ya están en el historial.
- Este repositorio se comparte; antes de un `git pull`, `git novedades` (ver §9) muestra qué cambió del otro lado sin mezclar nada.

---

## §8 · Operación

- **Las migraciones van siempre por el ledger**, nunca con `psql`: `psql` se saltea el checksum, el lock y el control de huecos, y no deja registro.
  ```
  py -3.13 cli/migrar_asistente.py --estado
  py -3.13 cli/migrar_asistente.py --aplicar
  ```
  Con el `.env` completo cargado, el migrador elige `MIGRATOR_DBUSER` —el del **CRM**— y responde `permission denied for schema asistente`. No falta ninguna credencial: se corre vaciando ese override solo para el comando, y conecta con `DBUSER`. Ni `MIGRATOR_DBUSER` (`crm_migrator`) ni `MOTOR_DBUSER` (`motor_user`, el tráfico del motor) pueden leer el ledger. Ver DESPLIEGUE.md → **Diagnóstico**.
- **La config no se aplica sola.** Un `pull` que trae `tenants/*.config.yaml` cambiado deja el entorno corriendo la versión vieja. Cargarla con `cli/cargar_config.py`; si se **niega**, no forzar a ciegas: hay algo en la base que el archivo no trae (típico: un agente creado desde la interfaz). Exportar, revisar el diff, y recién ahí.
- **Horas siempre en America/Bogotá al reportar.** La base y los logs son UTC.
- **Nunca `pnpm check` en Windows con Docker arriba** — rompe el frontend por truncamiento de rutas. Usar `docker exec <frontend> pnpm check`, o un worktree aislado sin contenedor de frontend.
- **Dónde vive cada interruptor importa.** El de autonomía **no** está en `tenant_config` y no es capricho: esa ruta falla ABIERTA por dos caminos medidos (`api.py::_config_de` sirve una copia cacheada cuando no puede comprobar la versión, y `fuente.cargar` cae al YAML de la imagen si la base no responde — cortar la base reactivaría la autonomía). Vive en `asistente.interruptor_autonomia`, se lee sin caché antes de cada escritura y falla CERRADO. Ver [nucleo/seguridad/interruptor.py](nucleo/seguridad/interruptor.py). Igual criterio para `RELOJ_HABILITADO`: la config del tenant dice *qué* hacer; si un proceso debe estar corriendo es una decisión de operación.

---

## §9 · Configuración de una sola vez por máquina

Git no versiona hooks ni alias — se activan a mano una vez por copia local:

```
git config core.hooksPath .githooks
git config alias.novedades '!git fetch origin && echo "--- commits nuevos ---" && git log HEAD..origin/fix/integracion-wisphub --oneline && echo "--- archivos que cambiaron ---" && git diff --stat HEAD origin/fix/integracion-wisphub'
```

**Sin esa primera línea no hay puerta.** Los hooks de este repo no corren hasta que `core.hooksPath` apunte a `.githooks`, y un hook que no corre es exactamente la falla que §6 llama *código construido no es código que corre*. Comprobalo:

```
git config core.hooksPath      # tiene que devolver: .githooks
```

Qué hace cada uno:

| Hook | Qué hace |
|---|---|
| `post-merge` / `post-checkout` | Avisan cuando llega un cambio en los documentos de contexto, en la config de un tenant o una migración nueva — las tres cosas que **no se aplican solas** y cuyo síntoma, cuando faltan, no señala la causa |
| `pre-commit` | **Bloquea** un secreto o un artefacto de sesión en el stage, y la guarda de arquitectura en rojo cuando el cambio toca `nucleo/`. **Avisa** —sin trabar— qué exige el cambio según §6 y qué agente debería mirarlo |

El `pre-commit` no verifica que un auditor haya corrido, y es a propósito: no hay artefacto que lo pruebe, y bloquear por algo que no se puede medir solo enseña a fabricar la marca que destraba. Bloquea lo medible; el resto lo recuerda. Para saltearlo a propósito: `git commit --no-verify`, **y decirlo al entregar**.

---

## §10 · Cómo se toman decisiones

- **Lo que varía por empresa es configuración; lo que la interpreta es motor.** Esa pregunta se responde antes de escribir la primera línea.
- **Medir antes de decidir, y dejar escrita la medición.** Las decisiones de este proyecto se sostienen en números: *7 de 63* conversaciones escaladas reciben un mensaje posterior; *136 de 300* tickets traen un documento embebido; el mismo equipo sano devuelve `1 de 3` y `3 de 3` en corridas seguidas. Una decisión sin medición se reabre sola cada sesión.
- **No reabrir una decisión cerrada sin una medición nueva que mueva el número** que la cerró.
- **Toda decisión se registra con fecha, evidencia y el error que la originó**, en el documento que corresponda por §1. Ese patrón es lo más valioso que tiene el repositorio: no lo rompas escribiendo conclusiones sin su porqué.
- **Escalar al humano** cuando la garantía no se puede dar en código: una lectura que no se puede comparar contra el dato real, una acción **crítica** (PRD §2), un efecto que ningún endpoint puede confirmar. Cada escalamiento es trabajo que todavía no se reemplazó: una lista a achicar (PRD §1), no el lugar seguro por defecto.

---

## §11 · Protocolo para agentes IA

**Antes de tocar nada**

1. Leer §1 en orden. PRD y ARQUITECTURA se leen **del disco**, completos, sin que se pida.
2. `git fetch` antes de afirmar cualquier estado de git, y antes de dar por buena una rama.
3. Lo que un recuerdo o un resumen diga sobre un archivo, función o bandera: **verificar que siga existiendo** antes de recomendarlo.

**Mientras trabajás**

- Responder primero **si se puede y qué hace falta**; los obstáculos no bloqueantes van después, y solo tras leer el código.
- No ampliar el alcance en silencio, y no achicarlo tampoco: si algo queda fuera, se dice explícitamente y por qué.
- Un dato de empresa nuevo se modela como configuración (§3.3), aunque parezca más trabajo hoy.

**Nunca sin permiso explícito**

- `push` a la rama de despliegue, o cualquier cosa que toque producción.
- Leer `.env` o cualquier archivo de secretos.
- Mocks productivos, capturas contra producción, `--forzar` a ciegas sobre config o migraciones.

**Al entregar**

- Decir **qué se verificó y cómo**, distinguiendo medido de inferido. Si una prueba no se corrió, decirlo; si falló, mostrar la salida.
- Decir qué quedó fuera y por qué. Reducir el alcance es decisión del usuario, no del agente.
- **El PRD se actualiza en el mismo commit que el cambio** cuando cambia lo que Dexter hace o se toma una decisión: §4.1 si cambió lo que hay, §4.2 + §8.17 + §5 si avanzó una ola, una §8.x nueva —con fecha, evidencia y el error que la originó— si se decidió algo. Si no corresponde, decirlo al entregar: *"PRD sin cambios: <motivo>"*. Regla del 30/10/2026: ese día el PRD describía un modelo local retirado en agosto y una lista "por construir" ya construida, y una sesión lo leyó como presente. El `pre-commit` lo recuerda (§9); no lo bloquea, porque no se puede medir si un cambio "merecía" PRD sin enseñar a fabricar la edición que destraba.
- Si el trabajo cerró un gate o cambió el estado, actualizar [SPEC/DEXTER_ESTADO_ACTUAL.md](SPEC/DEXTER_ESTADO_ACTUAL.md): **un gate no está cerrado hasta que ese archivo lo refleje**, y se poda al actualizar — una sección vieja no es inocua, la siguiente sesión la lee como verdad.

- **Ese archivo tiene un solo escritor: la sesión de `integrar-centro-mando`.** Las demás **no lo editan**; entregan el hash y una línea de qué cerraron, y la sesión dueña lo escribe. Regla del 24/09/2026, con su evidencia al final del propio archivo (`UN SOLO DUEÑO DEL ESTADO`): ese día tres sesiones se cruzaron tres veces —dos arreglaron el **mismo defecto** sin saberlo, dos editaron el archivo y sus copias divergieron 252 líneas, y una rebaseó commits ajenos sin avisar—. Un documento de autoridad con dos escritores no es autoridad: son dos borradores con el mismo nombre.

- **Para afirmar que algo está desplegado se compara el contenido, no el hash.** `git patch-id --stable` contra la rama de despliegue; `merge-base --is-ancestor` **no ve un commit rebaseado por otra sesión** y lo cuenta como ausente estando presente. Así se midió mal el 24/09 y el propio archivo de estado terminó afirmando lo contrario de la realidad, dos veces el mismo día, una en cada dirección.

### §11.1 Los agentes de este repositorio

Viven en [.claude/agents/](.claude/agents/). **No están partidos por cargo** (arquitecto / desarrollador / QA) sino por **superficie de falla**: cada uno tiene su procedimiento, sus archivos y su comando. El rol de "arquitecto" es este archivo más la sesión principal; el de "desarrollador" es la sesión principal, que es la única que puede repreguntarle al usuario.

| Agente | Cuándo se invoca | Escribe |
|---|---|---|
| `orquestador` | **Al arrancar, o antes de commitear**: clasifica el cambio y devuelve qué agentes corren y cuáles se saltean, con su motivo. No ejecuta a los demás — devuelve el plan | No |
| `arquitecto-dexter` | **Antes de construir algo nuevo**: ¿ya existe? ¿dónde vive? ¿código o configuración? | No |
| `verificador-de-api` | Antes de que un filtro, endpoint o parámetro nuevo entre al catálogo | Solo la skill de esa API |
| `revisor-de-pii` | Al tocar listas blancas, campos de texto libre, logs o cualquier dato que llegue al modelo | No |
| `auditor-de-frontera` | Al tocar una herramienta con efecto, la frontera, el techo, el interruptor o la idempotencia | No |
| `corredor-de-evaluacion` | Después de cambiar prompt, catálogo o modelo; lee la **traza**, no la redacción | No |
| `guardia-de-config` | Deriva repo ↔ base. La revisión barata y frecuente: tras un `pull`, al cargar config | No |
| `guardia-de-release` | Checklist completo de salida: ledger, variables, guardas, git. Delega config en el anterior | No |
| `auditor-independiente` | Al cerrar un bloque, antes de integrarlo: busca el hueco que quien construyó no puede ver | No |

Ocho de los nueve son **de solo lectura a propósito**: su valor es una pasada independiente, y un auditor que además edita empieza a defender lo que escribió. Ninguno hace `push`, despliega ni toca producción.

**Un subagente no lanza subagentes.** El `orquestador` devuelve el plan; la sesión principal es la que ejecuta a los demás. No le pidas que "corra el flujo": pedile el plan, y seguilo.

*Nota de historia: los agentes nacieron en `d97ea22`, un commit que además arrastró artefactos operativos de sesión (`.playwright-mcp/`, lanzadores) que no forman parte del sistema. El `pre-commit` de §9 existe en parte para que no vuelva a pasar.*

**Dos capas que no se mezclan.** Estos ocho son agentes **para construir Dexter**, y viven en `.claude/agents/`. Los *agentes del producto* —el router, `soporte_tecnico_cliente`, `facturacion_cliente`, `ventas`— son roles del tenant, viven en `asistente.tenant_config`, se editan desde `/agentes` y no son código. Que la palabra sea la misma no los vuelve lo mismo: uno se toca con un commit, el otro con `cli/cargar_config.py`.

**Cobertura, y su hueco.** Los ocho cubren el **motor**. Un cambio en `django-crm/frontend/` o en `apps/tecnicos-mobile/` hoy solo encuentra a `arquitecto-dexter` y `auditor-independiente`.

```
Agentes futuros, no creados todavía:
  especialista-frontend   (SvelteKit: accesibilidad, estado, privacidad en la UI)
  especialista-mobile     (Flutter: operación offline, conflictos, sincronización)

Crear cada uno cuando ese módulo tenga carga suficiente y una falla propia
que ya haya costado tiempo — no antes. Un agente sin cicatriz no encuentra nada.
```

### §11.2 Flujo de cambios con agentes

**Cuándo aplica.** Un cambio es *relevante* si cumple al menos una: toca `nucleo/`, agrega o modifica una herramienta del catálogo, llama a una API externa, produce un efecto fuera del sistema, o cambia qué dato llega al modelo. Una corrección de texto, un ajuste de estilo o un arreglo de una línea con su guarda ya en verde **no** necesita el flujo: aplicarlo a todo lo convierte en ceremonia, y una ceremonia se saltea.

```
Idea nueva
    │
    ▼
1. arquitecto-dexter        ¿ya existe? ¿dónde vive? ¿código o configuración?
    │                        — puede terminar el trabajo acá, y eso es un éxito
    ▼
2. verificador-de-api       solo si toca un sistema externo: el contrato real,
    │                        medido, no el documentado
    ▼
3. implementación           sesión principal (la única que puede repreguntarte)
    │
    ├──► 4a. auditor-de-frontera     ¿qué acción tiene efecto, y por qué caminos?
    ├──► 4b. revisor-de-pii          ¿qué dato sale, y hacia dónde?
    │        (independientes: van en paralelo)
    ▼
5. corredor-de-evaluacion   la traza, no la redacción
    │
    ▼
6. auditor-independiente    el hueco que quien construyó no puede ver
    │
    ▼
7. guardia-de-config  →  guardia-de-release
    │
    ▼
una persona decide el deploy
```

### §11.3 Comandos, objetivos y `/goal`

Cuatro comandos en [.claude/commands/](.claude/commands/), y una regla que los ordena.

| Comando | Cuándo |
|---|---|
| `/inicio-sesion` | Al abrir la sesión. Lee la jerarquía de §1, mide git con `fetch`, lista los objetivos abiertos y comprueba que las puertas estén puestas |
| `/objetivo <qué lograr>` | Antes de construir algo grande. Escribe la ficha y **emite la condición `/goal` lista para pegar** |
| `/verificar` | Todos los días. Aplica la tabla de §6 sobre el diff actual |
| `/cerrar-bloque` | Al terminar: guardas + `auditor-independiente` + actualizar la autoridad del estado |

**`/goal` no es dueño del objetivo; el dueño es el archivo.** `/goal` fija una condición de término y un modelo evaluador decide, después de cada turno, si seguir — es el **motor**, y vive una sesión. El **contrato** vive en `SPEC/objetivos/<slug>.md`, versionado, y su cierre se refleja en `SPEC/DEXTER_ESTADO_ACTUAL.md`, que sigue siendo la autoridad. Si la condición y la ficha difieren, manda la ficha.

Dos cosas que hay que saber antes de lanzar un `/goal` acá:

- **El evaluador no corre comandos ni lee archivos**: juzga solo lo que aparezca en la conversación. Por eso los criterios de aceptación se escriben como *comando + salida pegada*, nunca en prosa — es la misma regla del método de §6, aplicada al evaluador.
- **`/goal` no cambia el modo de permisos.** Para que los turnos corran solos hace falta auto mode, y eso son turnos autónomos sobre un árbol donde **push es deploy**. Las restricciones van escritas **dentro** de la condición (no push, no `tenant_config`, no los 56 casos), y el `pre-commit` de §9 es la red que sí mide — pero solo si `core.hooksPath` está puesto.

**Para lo recurrente, `/goal` no sirve**: una auditoría no tiene estado final. `/loop` corre por intervalo y **muere con la sesión** (sirve para vigilar una corrida larga o un despliegue); lo que tiene que pasar cuando no estás es `/schedule`, y **solo sobre el repositorio** — nada que necesite la base de producción, sus credenciales, ni que escriba `tenant_config`.

**Los pasos se saltean diciéndolo, nunca en silencio.** Si un cambio no toca una API externa, el paso 2 no corre y se dice. Si un paso se omite por tiempo, eso se declara al entregar — omitir sin decirlo es lo que convierte un proceso en un adorno.

---

## §12 · Decisiones congeladas

Cada una costó un incidente, una medición o las dos. No se redescubren ni se revierten sin decisión explícita.

**Del seguimiento de campo** (objetivo cerrado el 30/09/2026; detalle y evidencia en
[SPEC/objetivos/seguimiento-campo-por-ticket.md](SPEC/objetivos/seguimiento-campo-por-ticket.md)):

- **El estado operativo es UNA sola máquina.** La salud del seguimiento es derivada
  y no se guarda: un veredicto guardado diría «al día» mientras el reloj corre.
- **`requiere_noc` no equivale a `bloqueada`.** Un trabajo esperando al cliente está
  detenido y no lo destraba el NOC. Son dos filtros y los dos dicen la verdad.
- **La hora del teléfono nunca decide sola un vencimiento.** La referencia es cuándo
  el reporte LLEGÓ. La hora del dispositivo se guarda para reconstruir la historia.
- **Un bloqueo que espera al NOC pausa la ventana; uno normal no.**
- **Resolver un bloqueo abre una ventana nueva**, no devuelve el reloj anterior: un
  trabajo destrabado no nace vencido.
- **Un AVANCE sin INICIO es válido**, y visible como anomalía. Un reporte perdido es
  peor que uno desordenado, y la línea de tiempo no se reordena para que parezca
  prolija.
- **Sin latido en la aplicación, Dexter no afirma «sin sincronización reciente».**
  Medido: la cola se drena por eventos de la interfaz, así que la ausencia de
  contacto no distingue «sin señal» de «app cerrada en el bolsillo».
- **El backend decide, la pantalla representa.** La diferencia entre «no reportó» y
  «no sé si tiene señal» es una acusación, no un detalle de formato: no puede vivir
  en dos lugares.

- **`ACCION_CONFIRMADA` no significa que el problema del cliente esté resuelto.** Significa que la acción produjo el efecto técnico que el sistema puede medir — en `reiniciar_ont`, que el equipo reinició y volvió. Que la casa tenga internet no lo dice ningún endpoint: lo sabe el cliente, y hay que preguntárselo. Ver [nucleo/seguimiento/verificacion_accion.py](nucleo/seguimiento/verificacion_accion.py).
- **La condición de éxito de una acción no puede ser una mejora del ping.** Medido dos veces: el mismo equipo sano devuelve `1 de 3`, `2 de 3` y `3 de 3` en corridas seguidas (15/08/2026), y un reinicio real y confirmado dejó el ping en `3 de 3` **antes y después** (02/09/2026). Lo que prueba un reinicio es `last_status_change`: un sello discreto, comparado contra sí mismo.
- **Una conversación escalada le sigue contestando al cliente, a propósito.** Mientras está en pausa y **ninguna persona escribió todavía**, cada mensaje recibe el texto del tenant (`escalamiento.mensaje_ya_escalada`, uno solo; lo que varía por motivo es el *anuncio* inicial). En cuanto una persona escribió, el bot se calla: repetir "un compañero lo va a revisar" después de "ya se realizó su cambio" contradice al equipo. Se evaluó callar y se decidió NO hacerlo (12/09/2026): solo **7 de 63** conversaciones escaladas reciben algún mensaje posterior, así que la redundancia que ahorraría es chica y el costo es asimétrico — quien escribe y no recibe nada no puede distinguir "me están leyendo" de "esto está roto". No reabrir sin una medición nueva que mueva ese 7 de 63.
- **Una mutación externa se ejecuta una vez, y la garantía vale lo que valga el `origen`.** `asistente.operaciones_externas` excluye por clave primaria (`insert ... on conflict do nothing`), nunca por un `select` previo — ahí vive la carrera. La clave es `origen|herramienta|hash(argumentos RESUELTOS)`, no los que propuso el modelo, y el `origen` identifica la SOLICITUD: el wamid en WhatsApp, el `run_id` en el scheduler, la cabecera `Idempotency-Key` en `/interno`. Una clave nueva por intento es un identificador único, **no** una clave idempotente. Lo que no puede prometer: si la llamada salió y la respuesta se perdió, nadie sabe si el tercero la aplicó.
- **Entrega: `aceptado ≠ entregado ≠ leído`**, y `unknown ≠ failed`. Solo un rechazo definitivo habilita reintento; un `pendiente` jamás se reenvía — el cliente lo recibiría dos veces.
- **Persistencia: guardar primero, entregar después.** Un fallo de entrega nunca borra lo escrito, y un éxito que no quedó registrado no es un éxito. **Ninguna transacción de base abierta mientras se espera una operación externa.**

---

## §13 · Deuda y riesgos conocidos

Escritos para que no se redescubran cada sesión. Ninguno es un descuido: son decisiones pendientes con su motivo.

| # | Qué | Por qué importa |
|---|---|---|
| D1 | **CI — cerrado el 24/09/2026.** `cli/correr_pruebas.py` corre las 145 como subprocesos y `.github/workflows/pruebas.yml` las dispara en cada push. Distingue FALLO de NO SE PUDO CORRER. **Sigue abierto**: las 52 que piden Postgres no corren en CI todavía (falta un servicio de base en el workflow), y quedan 2 en rojo de antes | Su primera corrida encontró un gate sin clasificar que tres guardas venían señalando en rojo sin que nadie las corriera |
| D2 | **El deploy no tiene puerta** — *parcialmente cerrado (23/09/2026)*. El `pre-commit` de §9 ya bloquea un secreto o artefacto en el stage y la guarda de arquitectura en rojo, y recuerda el resto. Lo que **sigue abierto**: corre solo en la máquina que hizo el `git config` de §9, y un push a la rama de despliegue publica sin que nada haya corrido antes | Junto con D1: nada del lado del servidor impide desplegar con una guarda en rojo |
| D3 | **Monolitos de archivo** (§2) | Superficie de conflicto alta entre sesiones y revisiones difíciles |
| D4 | **El motor corre con `--workers 1`** y el historial caliente vive en RAM del proceso. *Decidido el 31/10/2026 que se queda así* (PRD §8.17, Ola 4): un turno es casi todo espera de red y los hilos la absorben; se reabre si se mide CPU saturada o hace falta una segunda réplica. Lo que perdía —los turnos en vuelo en cada despliegue— ya no: `nucleo/canales/en_vuelo.py` | Techo real de escala; subirlo exige antes mover a la base el candado por conversación, el cupo por empresa y el historial |
| D5 | **El segundo ISP: el pegamento ya está, la topología no (31/10/2026).** El motor, el frontend y el backend Django ya son multi-empresa: el frontend saca la empresa de la sesión (`lib/server/v2/tenant.js`, con guarda) y el backend de la **organización de cada objeto** (`operaciones/areas_del_tenant.py::tenant_de`, que se la pregunta al motor, sin default), con guarda: `common/tests/test_motor_tenant_falla_cerrado.py` falla si algo vuelve a leer la empresa del entorno. El compose ya no declara `MOTOR_TENANT`, `ASISTENTE_TENANT` ni `PRIVATE_ASISTENTE_TENANT`, y el buzón de solicitudes es de cada organización (Ajustes → Organización) | Lo que quedaba se resolvió el 31/10/2026 (PRD §8.17, Ola 4): el reloj descubre las empresas en la base, el dominio del webhook es de la instalación (mudanza en DESPLIEGUE.md §4.d) y `--workers 1` se queda (D4). Falta el paquete base de agentes |
| D6 | **Un solo modelo externo, sin respaldo local.** Un nombre de modelo mal escrito falla el turno en vez de degradar | Ver PRD RNF-01 |
| D7 | **`editor._editar` reescribe defaults ausentes**: una mutación de una clave produjo 68 hojas distintas | El diff de una edición mínima deja de ser auditable |
| D8 | **`test_rutas_sql` cuenta bases globales** — falla si otra suite crea bases en paralelo | No bloqueante; correrla sola hasta arreglarla |
| D9 | **Sentry apagado a propósito**, y no se enciende hasta resolver si un proveedor externo de monitoreo entra en la autorización de tratamiento | [OBSERVABILIDAD_Y_PRIVACIDAD.md](OBSERVABILIDAD_Y_PRIVACIDAD.md) |
| D10 | **Cerrado el 30/10/2026.** Las secciones duplicadas del PRD pasaron a §8.10b (TR-069) y §8.10c (`no_internet`); ninguna referencia apuntaba a ellas. El mapa de `ARQUITECTURA.md` ya se había corregido el 24/09/2026 | — |
| D11 | **Dos guardas del turno no degradan: matan el proceso.** `motor.py:3229` (índice de habilidades) y `:3279` (`registrar_sin_resultados` del RAG) envuelven la llamada en `except Exception`, y la capa de conexión lanza **`SystemExit`**, que no hereda de `Exception`. Medido el 25/09/2026 al armar `tests/test_system_identidad_no_queda_obsoleto.py`: sin credenciales de base, el turno no degrada — muere | El comentario de la primera dice literalmente *«Nunca rompe el turno: sin habilidades el agente trabaja como venía trabajando hasta hoy»*, y es falso para este caso. Riesgo real bajo (gunicorn siempre tiene la base), pero es el patrón que §6 llama *una prueba que dice que algo existe no prueba que funcione*. Es de la familia «cómo degradar cuando una dependencia falla», **no** del ciclo de vida del contexto: no se arregla de paso junto a ese trabajo |

# PRD — Dexter: la operación de un ISP con IA

> **Documento de Requisitos de Producto (Product Requirements Document)**
> Plataforma SaaS multi-empresa para proveedores de internet. Reescrito en sus §1–§3 el 30/10/2026 (ver §8.17): la versión anterior describía un asistente interno con un modelo local, que dejó de ser el producto en agosto. **El objetivo y el principio de autonomía (§1, §2) los fijó el dueño del producto el 02/11/2026 (§8.18)**: mandan sobre cualquier otra línea de este documento que diga lo contrario.

---

## 1. Resumen ejecutivo

Dexter es una plataforma para ISPs que **atiende a sus clientes por WhatsApp, responde a sus colaboradores por web y coordina su operación de campo** (Supervisor, Despacho, app de técnicos), consultando y actuando sobre los sistemas de la empresa: WispHub, SmartOLT y el CRM. Es multi-empresa: dar de alta un ISP es configuración, no código (ARQUITECTURA.md).

**El objetivo es reemplazar la mano de obra humana de un ISP en el mayor porcentaje posible.** Los agentes hacen el trabajo; una persona interviene solo para aprobar las acciones **críticas** —las que pueden causar daño a la empresa (§2)— y en lo que el sistema todavía no sabe resolver, que es una lista a achicar, no un estado deseado. Primer despliegue: Rapilink (~7.272 clientes activos). El modelo de lenguaje es DeepSeek vía API, amparado en la autorización de tratamiento que firma el cliente (RNF-01); la historia del modelo local está en §7.1.

El sistema **no entrena** un modelo: lo integra mediante *tool calling* a las APIs de la empresa, con validación, filtrado de datos sensibles y una frontera de autorización en código antes de cualquier efecto.

---

## 2. Problema, tesis y principio

### Problema

Un ISP crece en clientes más rápido que en personas. Cada cliente nuevo trae mensajes, tickets, visitas y cobranza, y hoy cada uno pasa por alguien que busca el dato en tres sistemas, decide y lo vuelve a escribir en otro. El costo de atender crece con la base de clientes; el margen no.

### Tesis de negocio (30/10/2026)

> **Los agentes hacen el trabajo de la operación; las personas aprueban lo crítico.**

Dexter toma el trabajo completo, no solo el volumen: el primer contacto, el diagnóstico, la clasificación, la resolución, el reparto, el seguimiento, el cierre y el aviso. Cada tarea que hoy hace una persona y que no es crítica es una tarea que Dexter debería hacer sola. El resultado para el ISP es operar con mucha menos gente, no solo crecer sin contratar.

*Hasta el 02/11/2026 este párrafo decía "se vende como capacidad y no como reemplazo de personal". El dueño del producto lo corrigió: el objetivo es reemplazar la mano de obra humana lo más posible (§8.18). Lo que sí se conserva de aquel párrafo es que el cliente final puede pedir una persona y llegar a ella (§10): eso es un derecho del cliente, no un paso del trabajo.*

### Métrica norte y sus contrapesos

**Norte: casos resueltos por persona del equipo, por mes**, por empresa. Se calcula, no se declara (§12.5: el código calcula).

| Métrica | Qué mide | Por qué está |
|---|---|---|
| **Resolución sin persona** | % de conversaciones de clientes, en canal real, que se cierran sin que una persona escriba, tome el caso ni apruebe una acción | Es la palanca directa de la tesis |
| **Recontacto a 72 h** | Mismo cliente que vuelve a escribir dentro de 72 h del cierre | Contrapeso: una resolución falsa sube la métrica de arriba y baja esta |
| **Satisfacción** | Encuesta de cierre por WhatsApp | Contrapeso: cerrar rápido no es resolver |
| **Visitas evitadas** | Reinicio remoto con `ACCION_CONFIRMADA` y sin visita agendada en los 7 días siguientes | La visita es el costo más alto de un ISP |
| **Minutos humanos ahorrados** | Conversaciones resueltas sin persona × minutos por conversación, más visitas evitadas × minutos por visita; los dos los declara cada empresa | Traduce la métrica al idioma de quien compra |
| **Tiempo hasta resolución** | Del primer mensaje al cierre | Calidad percibida |

**Regla:** un cambio que sube *resolución sin persona* mientras sube el *recontacto* o baja la *satisfacción* es una regresión, aunque el número principal mejore.

### Principio: autónomo por defecto, una persona solo en lo crítico (02/11/2026)

| Eje | Dirección |
|---|---|
| **Alcance** — cuántos sistemas ve, cuántas preguntas responde, cuántas tareas toma | **Crece sin techo.** Aquí vive el valor |
| **Autonomía** — qué ejecuta sin que una persona lo apruebe | **Todo, salvo lo crítico.** Por defecto el agente ejecuta solo; una persona aprueba únicamente las acciones críticas |

**Qué es crítico — la definición, completa.** Una acción es crítica si un error suyo puede dañar a la empresa, y eso pasa solo cuando:

1. **mueve dinero o cambia lo que se le cobra a un cliente**: registrar un pago, una promesa de pago, reactivar a un suspendido, un descuento, anular una factura;
2. **deja a un cliente sin servicio de una forma que no se recupera sola, o le da un servicio que no paga**: cambiar el tipo de ONU, suspender, cancelar, encender la televisión;
3. **afecta a muchos clientes a la vez**: un aviso masivo, un cambio sobre un nodo o una OLT entera;
4. **borra datos o expone datos personales** fuera de lo que autoriza el cliente (Ley 1581);
5. **compromete a la empresa con un tercero**: un contrato, una compra, cancelar una venta.

Lo que no encaja en ninguna de las cinco **no es crítico, aunque hoy pida aprobación**, y lo hace el agente sin pedir permiso: responder, diagnosticar, clasificar, crear, actualizar y cerrar tickets, reiniciar un equipo, pasar un caso a Despacho, armar la jornada, crear y repartir órdenes, cargar el material, recordarle al técnico, avisarle a un cliente. Que una acción no crítica siga pidiendo aprobación es un pendiente de producto, no una precaución.

**La persona sale; la garantía no.** Lo que antes revisaba una persona lo revisa el código: antes del efecto (la frontera, las precondiciones `exige_previas`, la idempotencia, la auditoría) y después, cuando hay cómo comprobarlo. Quitar la aprobación humana **nunca** quita la validación en código (CLAUDE.md §4: "seguridad en código, nunca solo en el prompt"). El interruptor de autonomía sigue apagando todo de un paso y falla cerrado (CLAUDE.md §8). Y los contrapesos de arriba —recontacto y satisfacción— son los que dicen si el reemplazo es real o solo un número.

**Cómo se declara.** Cada herramienta del catálogo de una empresa lleva `critica` (verdadero por omisión: lo que no se declara se trata como crítico). Desde el 04/11/2026 lo cambia un ADMIN en `/agentes`, en el bloque de autonomía de la acción, solo para las que tienen las garantías en código; volver a declararla crítica apaga la autonomía dada sin evidencia. Una acción que pasa por la cadena de aprobación y que la empresa declara `critica: false` se promueve a autónoma **sin esperar evidencia de aprobaciones**, siempre que cumpla las garantías en código —efecto verificable y previas comprobadas— y con la misma cadena de ejecución, topes y degradación sola (`nucleo/seguridad/autonomia_ganada.py`). La primera, el 02/11/2026: `reiniciar_ont` en Rapilink.

**Por agente, y dónde se controla.** La autonomía se decide **por agente**: la misma acción puede salir sola con el agente que atiende clientes y pedir aprobación con otro. Se ve y se cambia en **`/agentes`**, debajo de cada acción de cada agente («Lo hace solo» / «Pide aprobación»); `/capacidad` queda solo para medir. Qué agentes usan una herramienta lo dice `puede_consultar` de cada agente —no `Herramienta.roles_permitidos`, que nada del runtime consulta—. El permiso **no** vive en la configuración del agente (`tenant_config` falla abierto: caché y YAML de respaldo) sino en `asistente.autonomia_ganada`, que falla cerrado, con el agente como columna `rol` (nulo = todos). La fila propia de un agente manda sobre la general; una falla técnica (un efecto que no se confirma) baja **todo** lo activo de esa herramienta, porque dice que la acción no anda, no que un agente la usó mal. Las tareas del **Supervisor NOC** se ven en su tarjeta de `/agentes` y se cambian en **Supervisor NOC → Ajustes**, que tiene permisos propios (también el Jefe de Operaciones, no solo ADMIN).

**Lo crítico también puede soltarse, con evidencia.** Una acción crítica pasa a salir sola **solo** por el camino de la autonomía ganada (Ola 3, §8.17), que exige las cuatro condiciones de abajo. Ese camino ya no es la puerta de todo lo que se ejecuta: es la puerta de lo crítico.

*Historia de esta fila: hasta el 30/10/2026 decía "no crecer"; del 30/10 al 02/11 decía "crece acción por acción, solo con evidencia", lo que dejaba toda acción pidiendo aprobación hasta medirla. El dueño la fijó como está (§8.18). El riesgo que motivó "no crecer" —la lección de `gemma3`, §7.1— se cubre con validación en código, no con personas.*

Una acción **crítica** pasa de "una persona aprueba" a "la IA ejecuta" **solo si cumple las cuatro**:

1. **Su efecto se verifica en código después** — p. ej. `last_status_change` para un reinicio (§12, decisiones congeladas de CLAUDE.md). Sin verificación posible, siempre una persona (CLAUDE.md §10).
2. **Sus precondiciones se comprueban en código antes** (`exige_previas`), sobre datos medidos y no sobre el relato del modelo.
3. **Hay evidencia en esa empresa**: un mínimo de propuestas revisadas por personas en una ventana, con una tasa de aprobación sin cambios por encima de un umbral, y cero verificaciones fallidas atribuibles a la acción. Mínimo, ventana y umbral son configuración por empresa, con un piso fijo del núcleo que ninguna empresa puede bajar.
4. **Se degrada sola**: si las verificaciones fallidas o el recontacto de esa acción superan su umbral, vuelve a "una persona aprueba" sin intervención.

**Subir lo decide una persona viendo la evidencia; bajar lo hace el código.** El interruptor y el techo de autonomía (CLAUDE.md §8, PRD §8.6) siguen por encima de todo. Por este camino, hoy, **no** salen solas: `registrar_pago`, las cancelaciones, ni ninguna acción crítica cuyo efecto no se pueda medir.

> **Principio central:** *la inteligencia del sistema no está en el modelo, está en el catálogo de herramientas.* El modelo es la interfaz —traduce lenguaje a llamadas y datos a frases—; el conocimiento vive en los sistemas de la empresa y las garantías viven en el código.

### Requisitos permanentes de seguridad
- Cero exposición de datos sensibles innecesarios (IP, MAC, credenciales) al modelo.
- Cero acciones **críticas** sin aprobación humana, salvo las que ganaron autonomía por las cuatro condiciones de arriba. Las no críticas no piden aprobación: piden validación en código antes del efecto.

---

## 3. Usuarios y áreas

Dexter tiene **tres tipos de usuario**: el **cliente final** del ISP (por WhatsApp, atendido por los agentes `cliente_final`, `soporte_tecnico_cliente`, `facturacion_cliente` y `ventas`), el **colaborador** (por web, según su área) y la **cuadrilla de campo** (app móvil). *Hasta el 30/10/2026 esta sección decía "uso interno, nunca el cliente final", que dejó de ser cierto en agosto.* Para los colaboradores, el comportamiento y los permisos cambian por área:

| Área | Qué consulta / hace | Datos que SÍ necesita | Datos que NO debe ver |
|------|--------------------|----------------------|----------------------|
| **Soporte** | Estado de clientes, tickets | Nombre, estado, plan, facturas al día, saldo, fecha de corte, zona, **contacto (email, teléfono, dirección)** | IP, MAC, credenciales, precios del plan |
| **Facturación** | Facturas, pagos, cartera | Facturas, montos, estados de pago | Datos técnicos de red |
| **Técnica** | Datos de red, conectividad | IP, MAC, router, zona, ONU | (acceso técnico amplio) |
| **Administración** | Informes agregados | Datos consolidados/anonimizados | PII individual innecesaria |

> **Principio rector:** control de acceso por rol. Cada área ve solo las herramientas y campos que le corresponden.

---

## 4. Qué hay hoy y hacia dónde va

### 4.1 Lo que hay (medido el 30/10/2026)

| Superficie | Para quién | Qué hace | Dónde vive |
|---|---|---|---|
| **Atención por WhatsApp** | Cliente final | Un router deriva a especialistas: **soporte técnico** (diagnóstico de "no tengo internet" en 11 ramas con WispHub y SmartOLT, reinicio remoto, agendamiento de visita), **facturación** (estado de cuenta, comprobante de pago), **ventas** (cobertura, planes curados, solicitud). Cada especialista verifica identidad; las notas de voz se transcriben; una guardia revisa el texto antes de enviarlo; el escalamiento a persona tiene 10 motivos y el pedido explícito lo detecta el código | `nucleo/` (§8.8–§8.10c) |
| **Asistente web** | Colaborador | Soporte, facturación, administración (consultas agregadas, informes Excel/PDF), configuración guiada de sistemas nuevos | `/asistente`, `/configuracion-guiada` |
| **Bandeja** | Operador | El relevo IA ↔ persona: control, asignación, tomar y devolver, aprobar acciones, ventana de 24 h, plantillas, rótulos, reincidencia, carga del equipo; no leídos, etiquetas por chat, respuestas rápidas con «/», búsqueda en los mensajes; ubicación, contacto y reacción del cliente | `/conversaciones` (§8.11, §8.16, §8.20) |
| **Tickets y casos** | Operador | CRM con importación y conciliación horaria con WispHub, área por departamento, alta de tickets en WispHub, calidad (encuesta de cierre por WhatsApp) | `/tickets` (§8.14, §8.15) |
| **Supervisor y Despacho** | Coordinador / NOC | Detecta situaciones de red, clasifica la labor de cada ticket, arma de madrugada la jornada de cada cuadrilla por zona y labor, propone material del día por bodega y kit, revisa el cierre de cada orden y le recuerda al técnico lo vencido. La oficina le corrige cómo miró cada foto y le enseña por qué: lo aprendido vale para las fotos siguientes de ese tipo (§8.68, §8.69) | `/supervisor-noc` |
| **App de campo** | Técnico | Órdenes del día en el orden del Supervisor, trabajo sin señal, novedades de un toque, cierre con fotos, material recibido y escaneo de equipos. En una instalación: el contrato firmado en el teléfono (la IP la pone el servidor), el material precargado, «Activar ONU» en SmartOLT, apagado de fábrica (§8.34, §8.36), que la app exige antes de enviar a validación, con «No pude activarla» para cuando no se puede (§8.71), y el efectivo que cobra, que la oficina recibe en «Dinero de técnicos» (§8.37) | `apps/tecnicos-mobile` (Flutter) |
| **Inventario** | Bodega | Bodegas, custodia por técnico, material apartado por orden, devoluciones | `/inventario` |
| **Mensajes automáticos** | Empresa | Catálogo de 12 avisos por WhatsApp (ticket creado y cerrado, visita programada, recordatorio de pago, suspensión, confirmación y rechazo de pago, promesa, bienvenida, encuesta…), cada uno con su plantilla, su interruptor y su modo prueba. **Tienen disparador la encuesta y, desde el 30/10/2026 (sin desplegar), la visita programada**: los demás se configuran y no salen. Todo aviso proactivo pasa por `POST /avisos/evento` (`nucleo/seguimiento/avisos.py`), que aplica el horario de la empresa y busca el número | `nucleo/config/mensajes_catalogo.py` |
| **Centro de mando** | Dirección | Estado en vivo de cada agente | `/centro-mando` |
| **Gobierno** | Plataforma | Frontera de autorización de 8 pasos, interruptor, techo de autonomía, aprobación atada, idempotencia, listas blancas, redacción de texto libre, guardia de salida, auditoría sin datos | `nucleo/seguridad/` (§7.4, §8.6) |
| **Consumo** | Plataforma | Tokens y costo por empresa | `/consumo` |
| **Capacidad** | Dirección | Las seis métricas de §2 por período: resueltas sin persona con sus contrapesos (recontacto, satisfacción), visitas evitadas, minutos ahorrados, tiempo hasta resolver y casos por persona. *En código el 30/10/2026, sin desplegar* | `/capacidad`, `GET /reportes/capacidad` |

**Lo que todavía no hay**, y es lo que la tesis necesita (§2): una medición del trabajo que Dexter le ahorra a cada empresa; avisos que salgan solos; una forma de que una acción gane autonomía con evidencia; y un alta de empresa que no pida un desarrollador.

### 4.2 Hacia dónde va

El orden y el porqué están en §8.17. En una línea cada ola:

| Ola | Qué entrega | Cómo se sabe que sirvió |
|---|---|---|
| **1** | Tablero de capacidad · la falla de barrio se consulta antes de reiniciar · el backend falla cerrado sin empresa — **en código el 30/10/2026, sin desplegar** | Las seis métricas de §2 visibles por empresa; la batería pasa de 0/10 en falla de barrio |
| **2** | Los avisos del catálogo salen solos, más caída masiva y visita confirmada | Baja el volumen entrante en una caída; sube la satisfacción |
| **3** | Autonomía ganada, empezando por el reinicio remoto | Sube *resolución sin persona* sin que suba el recontacto |
| **4** | Alta de un ISP con WispHub + SmartOLT en un día y sin código; más de un proceso del motor | Una segunda empresa en producción |

### 4.3 Fuera de alcance (por ahora)
- Fine-tuning / entrenamiento del modelo.
- Una abstracción de "proveedor ISP" en código antes de que exista un cliente que no use WispHub (§8.17, decisión 6).
- Canal telefónico de voz (§8.17, "Qué no se hace").

*Esta lista decía "atención directa al cliente final" e "integraciones distintas a WispHub": las dos dejaron de estar fuera en agosto (WhatsApp, SmartOLT, BottleCRM).*

---

## 5. Requisitos funcionales

### Módulo Soporte (hecho)
- **RF-01:** Consultar datos de un cliente por ID de servicio.
- **RF-02:** Consultar datos de un cliente por número de cédula (endpoint `api/clientes/?cedula=`).
- **RF-03:** Consultar facturas de un cliente y su estado (pagada/pendiente).
- **RF-04:** Consultar estado de un ticket de soporte por su número.
- **RF-04b:** Consultar los tickets **abiertos de un cliente**, por ID de servicio o por cédula.
- **RF-05:** Registrar un pago (acción sensible, requiere confirmación humana).
- **RF-06:** Responder en español, en tercera persona sobre el cliente.
- **RF-07:** No inventar datos; si no existe, indicarlo explícitamente.

### Plataforma multi-área (hecho)
- **RF-08:** Autenticar al colaborador e identificar su área. ✅ JWT de BottleCRM (§8.1)
- **RF-09:** Exponer al modelo solo las herramientas permitidas para el área. ✅
- **RF-10:** Filtrar los campos devueltos según el área. ✅
- **RF-11:** Generar informes bajo demanda a partir de consultas en lenguaje natural. ✅
- **RF-12:** Exportar informes a formato descargable (Excel/PDF). ✅ (§8.4)
- **RF-13:** Registrar auditoría de consultas por usuario. ✅ (§8.2)
- **RF-14:** Responder consultas **agregadas** (conteos, totales, comparaciones por periodo o zona) mediante herramientas parametrizadas que el modelo compone y el código calcula (ver decisión §12.5). ✅
- **RF-15:** Toda respuesta agregada debe declarar los filtros y el periodo con que se calculó, para que el colaborador pueda detectar una interpretación errónea de su pregunta. ✅

### Hacia dónde va (§8.17)
- **RF-16:** Cada empresa ve, por período, las seis métricas de §2, calculadas por el código sobre conversaciones de canales reales. *(Ola 1)* ✅ en código, sin desplegar (§8.17)
- **RF-17:** Ninguna lectura del backend sirve datos sin una empresa resuelta: sin empresa, nada. *(Ola 1)* ✅ en código, sin desplegar (§8.17)
- **RF-18:** Un reinicio remoto solo se propone después de comprobar en código que no hay una caída compartida. *(Ola 1)* ✅ en código, sin desplegar (§8.17)
- **RF-19:** Cada aviso del catálogo de mensajes automáticos sale solo cuando ocurre su evento, si la empresa lo encendió; se agregan caída masiva y visita confirmada. *(Ola 2)* — *visita programada, ticket creado y caída masiva (con aprobación humana, pestaña Fallas de red) en código el 30-31/10/2026, sin desplegar*
- **RF-20:** Una acción **crítica** gana o pierde autonomía por empresa según las cuatro condiciones de §2, y la evidencia que la sostiene se puede ver. Las no críticas son autónomas sin pasar por acá (§2, §8.18). *(Ola 3)*
- **RF-21:** Un ISP con WispHub + SmartOLT se da de alta sin cambios de código ni deploy. *(Ola 4)* — *el reloj ya la descubre en la base y el webhook ya no depende de un dominio de empresa (31/10/2026, sin desplegar); falta el paquete base de agentes*
- **RF-22:** Un despliegue no se come el mensaje que el motor estaba atendiendo. Correr más de un proceso se decide cuando se mida CPU saturada o haga falta una segunda réplica, no antes (§8.17, Ola 4). *(Ola 4)* ✅ en código, sin desplegar

---

## 6. Requisitos no funcionales

- **RNF-01 · Privacidad:** cumplimiento con la Ley 1581 de 2012 (protección de datos personales, Colombia).
  - **Ya no hay modelo local** (agosto 2026). El diseño original dejaba Ollama on-premise como resguardo: un rol sin enrutar, o un `override` mal escrito, se quedaba en casa. Ese resguardo **dejó de existir** cuando se sacó Ollama del VPS al pasar los embeddings a la API de OpenAI — era su único consumidor y el servidor no tenía memoria de sobra. Hoy `modelo_por_defecto` es DeepSeek, así que **todo** sale a una API externa, amparado en la misma autorización de tratamiento de abajo. Un nombre de modelo mal escrito ya no se queda en casa: falla el turno (`cliente.py::resolver` lo interpreta como local y no hay local que responda).
  - **Excepción aprobada (agosto 2026): DeepSeek (`deepseek-v4-flash`) para todos los roles**, incluidos los que llevan PII (`soporte`, `facturacion`, `cliente_final`). Base legal: la autorización de tratamiento que firma el cliente al contratar **cubre transferencia internacional de datos** (Ley 1581, art. 26 — la transferencia a países sin nivel adecuado de protección es lícita con autorización expresa e inequívoca del titular). Confirmado sobre el texto vigente de Rapilink; los ~7.272 clientes activos ya lo firmaron.
  - **Transcripción de voz con OpenAI (`gpt-4o-transcribe`, activa desde el 30/09/2026)**: el audio del cliente sale a OpenAI. **Decidido por el usuario el 30/10/2026**: la autorización de tratamiento que el cliente firma al contratar cubre este uso, con la misma base que DeepSeek. Queda una comprobación de texto, no de decisión: que la autorización hable de proveedores tecnológicos en general y no nombre solo a uno. Para cada empresa nueva, su propia autorización tiene que cubrir a los dos proveedores antes de encender la transcripción.
  - Motivación medida, no solo de costo: el modelo local tarda 42.6 s por turno (~180 s si estaba descargado de memoria); DeepSeek, 4.7-12 s — hasta 17× más rápido en la misma tarea real (`cli/prueba_velocidad.py`). A ~$0.24 por cada 1.000 consultas, resuelve directamente la tensión de RNF-04 con el técnico en campo.
  - **La persistencia se reparte** (decisión de agosto 2026, al adoptar Supabase hospedado para la arquitectura multi-tenant). El criterio es uno solo: *sale a la nube lo que no identifica a una persona*.

| Dato | Dónde | Por qué |
|---|---|---|
| Corpus documental, fragmentos, embeddings | Supabase | Una guía de configuración de ONT no menciona a ningún cliente |
| Configuración, roles, sets de evaluación | Supabase | Sin PII |
| Agregados de consumo (`usage_daily`) | Supabase | Cifras, no personas |
| **Respuestas de la API de WispHub** | **No se persisten** | El registro de cliente trae 54 campos: cédula, dirección, coordenadas GPS y **cuatro contraseñas**. Nadie autorizó replicar eso, y el sistema no lo necesita para funcionar |
| Bitácora de acceso (`tool_calls`, `audit_log`) | Supabase, **solo metadatos** | Qué se consultó, quién y cuándo — nunca qué decía la respuesta |
| Contenido de conversaciones y número de WhatsApp | Supabase, **en claro** | Decidido en agosto 2026. Ver abajo |

  - **`tool_calls` guarda un resumen, no el payload:** `exito`, `n_registros`, `duracion_ms`, `codigo_error`. Es el mismo criterio que ya aplica `registrar_auditoria()` en el sistema actual, y cumple el propósito de auditoría sin replicar la base de clientes fuera del país.
  - **Conversaciones en claro, sin anonimizar** (decidido agosto 2026). Se evaluó anonimizar por patrones y se descartó: es fiable con cédulas y teléfonos pero imperfecta con nombres y direcciones, así que **no garantizaba cumplimiento y sí degradaba el historial de depuración** — lo peor de los dos mundos. La base legal correcta no es técnica sino la **autorización de tratamiento** que el cliente firma al contratar.
  - ✅ **Tarea legal resuelta** (agosto 2026): la autorización de tratamiento vigente de Rapilink contempla transferencia internacional. Es la misma base legal que habilita el uso de DeepSeek arriba.
  - **Retención sugerida: 12 meses** para conversaciones. Cubre depuración, auditoría y análisis; más allá es solo superficie de riesgo. Es configuración, no estructura.
  - ⚠️ **La región del proyecto Supabase se define una sola vez y no se puede cambiar sin migrar.** Elegirla es un paso previo a crear el proyecto, no posterior.
  - ⚠️ **Validación legal ahora obligatoria antes de producción**, no opcional: la adopción de infraestructura hospedada cambia el análisis que motivó este requisito.
- **RNF-02 · Seguridad en capas:** las reglas duras (filtrado de PII, confirmación de acciones sensibles) se aplican en **código**, no solo en el prompt. El prompt guía el comportamiento; el código garantiza los límites no negociables.
- **RNF-03 · Costo:** DeepSeek cuesta ~$0.24 por cada 1.000 consultas (agosto 2026); el consumo real por empresa se ve en `/consumo`. El costo que importa para la tesis no es el del modelo sino el de cada caso que termina en una persona o en una visita: por eso la métrica norte (§2) es de capacidad, no de tokens.
- **RNF-04 · Rendimiento:** 4.7–12 s por turno con DeepSeek (RNF-01), medido sobre la tarea real. El techo de concurrencia hoy es de un proceso con 8 hilos para todas las empresas juntas, y se queda así a propósito: un turno es casi todo espera de red (§8.17, Ola 4); un segundo proveedor de respaldo ante una caída de DeepSeek espera a que su autorización de tratamiento esté resuelta.
- **RNF-05 · Mantenibilidad:** herramientas, filtros y prompts son configuración por empresa (`tenants/` como semilla, `asistente.tenant_config` como fuente de verdad); el núcleo no conoce a ninguna empresa y una guarda lo comprueba (ARQUITECTURA.md).
- **RNF-06 · Multi-empresa, fallando cerrado:** sin una empresa resuelta no se sirve ningún dato, en el motor (medido: 0 filas) y en el backend (Ola 1 de §8.17).

---

## 7. Arquitectura técnica

### 7.1 Stack

| Capa | Tecnología |
|---|---|
| Modelo de lenguaje | **DeepSeek** (`deepseek-v4-flash`) vía API, para todos los roles (RNF-01). Cliente: librería `openai`, contrato compatible |
| Embeddings y transcripción | OpenAI (`text-embedding-3-large`, `gpt-4o-transcribe`) |
| Motor | Python 3.13 · Flask + gunicorn (`nucleo/`) |
| Plataforma | BottleCRM vendorizado: Django + DRF + Celery (`django-crm/backend`) y SvelteKit (`django-crm/frontend`) |
| App de campo | Flutter, con operación sin señal (`apps/tecnicos-mobile`) |
| Base | PostgreSQL 17 (Supabase autoalojado, solo Postgres), migraciones por ledger propio (`supabase/`) |
| Sistemas del ISP | WispHub (gestión, tickets, facturas), SmartOLT (red de fibra), WhatsApp Cloud API (Meta) |
| Despliegue | Un VPS con Dokploy, autodeploy al pushear la rama de despliegue (§9, DESPLIEGUE.md) |

#### Historia — el modelo local (julio–agosto 2026)

Hasta agosto el motor corría un modelo local con Ollama. Se retiró por velocidad (42.6 s por turno contra 4.7–12 s, RNF-01) y por memoria del servidor. Lo que sigue queda porque sus lecciones aplican a **cualquier** cambio de modelo.

**Motor elegido: `qwen3:30b-a3b-q4_K_M`.** Es un modelo **MoE** (mezcla de expertos): 30B de parámetros totales pero solo **~3B activos por token**. Esa es la razón de la elección y no el tamaño: ocupa memoria como un 30B pero **calcula como un 3B**, que es lo único que lo hace viable sin GPU dedicada. Un denso equivalente daría ~2-3 tok/s en el equipo actual — inservible.

**Reparto por tarea — medido con `banco_pruebas.py` (agosto 2026):**

| Modelo | Elegir herramienta | Argumentos | Respeta el dato | Inventa | RF-15 | tok/s | `thinking` |
|---|---|---|---|---|---|---|---|
| **qwen3:30b-a3b** | ✅ 100% | ✅ 100% | ✅ 100% | 0 | ✅ 100% | 11.2 | 658 car. |
| **qwen3:4b** | ✅ 100% | ✅ 100% | ✅ 100% | 0 | ✅ 100% | 52.0 | 2.154 car. |
| **phi4-mini** | ❌ **12.5%** — no sirve para decidir | ❌ 12.5% | ✅ 100% | 0 | ✅ 100% | 57.9 | **0** |
| **gemma3:4b** | ❌ **No usar.** Su plantilla no maneja el rol `tool`: ignoró el dato entregado e **inventó** cliente, plan y factura. Viola RF-07. | | | | | | |

Configurable por `.env`: `MODELO_SLM` (decide) y `MODELO_REDACCION` (redacta).

> **Lección 1:** un modelo que no soporta el rol `tool` no falla con error — responde con datos inventados y tono seguro. Antes de cambiar de modelo hay que verificar que respeta el dato de la herramienta, no solo que "responde bien". Esto se comprueba con `banco_pruebas.py`, que **no llama a la API**: entrega resultados de herramienta fijos e inventados a propósito y verifica si el modelo los repite.

> **Lección 2 — decidir y redactar son habilidades distintas.** phi4-mini acierta el **100%** repitiendo el dato y el **12.5%** eligiendo la herramienta. Un modelo puede ser excelente en la segunda llamada e inútil en la primera, así que hay que medir las dos por separado. Es lo que justifica que `MODELO_SLM` y `MODELO_REDACCION` sean variables independientes.

**Sobre el razonamiento de Qwen3:** el modelo razona antes de responder y Ollama devuelve eso en un campo `thinking` separado. Medido: `think=False` **no** lo apaga (solo hace que el razonamiento crudo caiga en `content`, a la vista del asesor), y el interruptor `/no_think` tampoco. La estrategia es dejar que Ollama lo separe y **descartarlo del historial** — reenviarlo acumula 2.500–5.400 caracteres inútiles por turno.

> **Lección 3 — la latencia es el `thinking`, no el hardware.** Medido en la misma máquina: qwen3:4b genera 2.154 caracteres de razonamiento por turno y tarda 51.8 s; phi4-mini genera **0** y tarda 3.1 s. Son ~16× de diferencia y ambos van a la misma velocidad bruta (52 vs 58 tok/s). El tiempo no se va en calcular: se va **generando tokens que después se descartan**. Ninguna GPU corrige eso — solo los generaría más rápido. Por eso la 2ª llamada, donde el dato ya está resuelto y no hay nada que razonar, debe usar un modelo sin `thinking`.

> **Lección 4 — tok/s no es la métrica; el tiempo por turno sí.** El 30B-A3B genera a **11.2 tok/s contra 52 del 4B (4.6× más lento por token) y aun así responde antes**: 42.6 s contra 51.8 s. Razona con 658 caracteres donde el 4B necesita 2.154. Un modelo más grande puede ser **más rápido en la práctica** porque llega a la respuesta con menos rodeos. Comparar modelos por tok/s lleva a la conclusión contraria a la correcta.

*(Nota: la cifra histórica de ~25 s por turno se midió antes; las 51.8 s de agosto salen de una corrida con el modelo de 18 GB cargado en memoria. Las comparaciones entre modelos son válidas —misma corrida, mismas condiciones— pero el absoluto conviene remedirlo en frío.)*

### 7.1.1 Historia — el equipo de desarrollo y por qué MoE

| | |
|---|---|
| Equipo | ASUS TUF Dash F15 (portátil) |
| CPU | Intel i5-12450H, 12 hilos |
| RAM | **32 GB** |
| GPU | RTX 3050 Laptop — **4 GB de VRAM real** |

La VRAM es el límite: el panel de Windows reporta "20 GB totales", pero son 4 GB dedicados + 16 GB compartidos con la RAM del sistema, que van por el bus y no sirven para inferencia rápida. **Con 4 GB de VRAM no cabe ningún modelo grande en la tarjeta**, así que el peso recae en CPU + RAM — y ahí es donde MoE deja de ser una preferencia y pasa a ser la única opción viable:

| Modelo | Memoria | Cómputo/token | Estimado en este equipo |
|---|---|---|---|
| Denso 27B | ~17 GB | 27B | ~2-3 tok/s — inservible |
| **30B-A3B (MoE)** | ~18 GB | **3B** | **usable** |

Este equipo sirve para **construir y evaluar**, no para producción: es un portátil (hace throttling en cargas sostenidas como el informe de materiales) y no aguanta clientes concurrentes. La máquina de producción se decide **con los datos de `banco_pruebas.py`**, no con estimaciones.

### 7.2 Componentes y flujo de un turno

```
Cliente (WhatsApp, /canales/whatsapp/<empresa>)   ·   Colaborador (web, sesión del CRM)
        │
        ▼
[ 1. Canal ]  ──► empresa por la URL o por la sesión; nota de voz → texto; guardar el mensaje primero
        │
        ▼
[ 2. Turno ]  ──► ¿la conversación la tiene una persona? entonces la IA no responde (relevo, §8.11)
        │
        ▼
[ 3. Rol ]  ──► router → especialista; cada rol trae su prompt, su catálogo y sus listas blancas
        │
        ▼
[ 4. Bucle de herramientas ]  ──► el modelo propone llamada y argumentos, con tope de vueltas
        │
        ▼
[ 5. Frontera ]  ──► empresa → interruptor → techo → autorización → aprobación atada →
        │            auditoría → permiso → idempotencia → último metro (CLAUDE.md §5)
        ▼
[ 6. Herramienta ]  ──► WispHub / SmartOLT / CRM; veredictos calculados en código
        │
        ▼
[ 7. Listas blancas + redacción ]  ──► qué campos llegan al modelo, y sin PII en el texto libre
        │
        ▼
[ 8. Redacción y guardia de salida ]  ──► el modelo redacta; el código revisa el texto
        │
        ▼
[ 9. Escalamiento y seguimiento ]  ──► ¿hace falta una persona? ¿una visita? ¿una verificación?
        │
        ▼
Respuesta entregada (aceptado ≠ entregado ≠ leído)
```

### 7.3 Patrón de tool calling

El modelo propone; el código valida, ejecuta y filtra; el resultado vuelve al historial con rol `tool`, y el bucle sigue hasta que el modelo responde con texto o llega al tope de vueltas. *Esta sección describía dos llamadas fijas, del prototipo de consola; el bucle reemplazó ese diseño (§12.3, punto 2).*

### 7.4 Seguridad en dos capas (crítico)

- **Prompt (`SYSTEM`):** define el comportamiento deseable (tono, tercera persona, no inventar). Es guía, no garantía — un modelo puede ser inducido a desviarse.
- **Código:** garantiza los límites no negociables. Aunque el prompt fallara:
  - El **filtro de campos** (lista blanca por herramienta/área) impide técnicamente que IP, MAC o credenciales lleguen al modelo.
  - El filtro es **fail-closed**: si una herramienta nueva se agrega sin lista blanca, su resultado se descarta entero en vez de pasar crudo. Al extender el sistema, el olvido falla del lado seguro.
  - El filtro se aplica a **cualquier forma** de respuesta (objeto, lista, paginado). Un filtro que solo entienda objetos sueltos deja pasar listas completas con PII.
  - El filtro alcanza los **objetos anidados** (notación `servicio.id_servicio`). Dejar pasar un objeto entero porque su nombre está en la lista blanca es una fuga: el `servicio` que viene dentro de un ticket incluye la IP del cliente y el router con sus credenciales.
  - La **confirmación manual** impide ejecutar un pago sin aprobación humana.
  - **La guardia de salida** (`nucleo/seguridad/salida.py`, agosto 2026) es una tercera capa, agregada después de que las dos de arriba demostraran ser insuficientes: ambas protegen la *entrada* de datos al modelo, ninguna mira el *texto* que el modelo redacta antes de que llegue al cliente. Los casos dorados ya declaraban `responde_sin` para atrapar fugas de plomería interna (un código de error repetido tal cual, una fabricación sobre "cómo se sabe" la identidad), pero solo en evaluación — nada lo detenía en producción. La guardia corre el mismo chequeo en tiempo real, sobre los dos puntos donde `motor.py::responder()` devuelve texto redactado. Patrón con precedente en el rubro: Decagon lo llama *"capa de supervisor que atrapa errores antes de que el cliente los vea"* (investigado agosto 2026 comparando este proyecto contra Sierra, Decagon e Intercom Fin). **Deliberadamente no reusa `Rol.nunca_revelar`**: esa lista son nombres de *campo* para filtrar datos crudos de API, no frases prohibidas en lenguaje natural — `cliente_final` tiene `cedula` y `direccion` ahí, y el agente dice "pasame tu cédula" en cada verificación; buscar esa palabra en el texto libre habría bloqueado el flujo normal. Los patrones de la guardia son solo códigos internos del motor (`IDENTIDAD_NO_VERIFICADA`, `PRECONDICION_NO_CUMPLIDA`, etc.), tokens que nunca aparecen en español legítimo. Guarda: `tests/test_guardia_salida.py`.

#### Campos de texto libre — redacción por patrón (RESUELTO, agosto 2026)

El filtro controla **qué campos** pasan, no **qué contiene** cada campo. Un campo de texto libre puede traer embebido cualquier dato, y la lista blanca no lo ve.

Caso real detectado en producción: la `descripcion` de un ticket de instalación contenía nombre completo, teléfono, email, dirección, coordenadas GPS, número de documento, plan contratado con precio y un enlace público al PDF de la solicitud — todo en un solo string de 419 caracteres.

Se decidió **mantener `descripcion`**: es el contenido del ticket y Soporte no puede trabajar sin él. La minimización de datos que da la lista blanca **no aplica** a los campos de texto libre — ahí llega lo que el operador haya escrito — así que hacía falta una capa más.

**Implementado**: `nucleo/seguridad/redaccion.py` — patrones de cédula/teléfono (8-11 dígitos), email, URL y coordenadas GPS, aplicados sobre los campos que `Herramienta.campos_texto_libre` declara (propiedad del campo, no del rol — corre para cualquiera que consulte, sin repetir la declaración por área). Reemplaza cada coincidencia por una etiqueta (`[email oculto]`, etc.), conserva el resto del texto intacto — sacar la PII sin volver el campo inútil para quien tiene que atender el ticket.

**Verificado contra datos reales, no un ejemplo de laboratorio** (17/08/2026): de 300 tickets reales, **136 (45%) traían un número de 8-11 dígitos embebido en la descripción** — más frecuente de lo que el caso original hacía pensar. La redacción lo saca (`"Telefono: 3113683499"` → `"Telefono: [numero de identificacion oculto]"`) sin tocar el resto del texto.

**Límite honesto, no resuelto**: solo cubre patrones estructurados (números, emails, URLs, coordenadas). Un nombre propio o una dirección en prosa libre (`"Calle 45 #12-30"`) no se detecta — eso exigiría NLP, no regex, y queda fuera de este alcance.

Configurado hoy en `consultar_ticket` (roles `soporte` y `administracion`). Al agregar un campo nuevo a una lista blanca, preguntarse si es texto libre — si lo es, agregarlo también a `campos_texto_libre` de esa herramienta. Guarda: `tests/test_redaccion.py`.

### 7.5 Extender: una herramienta, un rol, una empresa

Todo se extiende por configuración del tenant, no por código: una herramienta se declara en el catálogo (`herramientas`, con sus filtros verificados y su lista blanca por rol), un rol en `roles` (prompt, catálogo, campos permitidos), y una empresa es una fila más en `asistente.tenant_config`. Lo que el núcleo interpreta vive en `nucleo/config/schema.py`. *Esta sección mostraba los diccionarios de Python del prototipo (`HERRAMIENTAS_POR_AREA`, `CAMPOS_POR_AREA`); ese patrón se convirtió en la configuración de hoy.* El procedimiento y sus guardas están en CLAUDE.md §3 y §6.

### 7.6 Notas de integración con WispHub

Documentación oficial: <https://wisphub.net/api-docs/> (el spec OpenAPI está en `https://wisphub.net/static/yaml/api/api-main.yaml`).

- **Base URL producción:** `https://api.wisphub.io` — confirmado en vivo. La doc usa `api.wisphub.net` en sus ejemplos; **nuestras llamadas van a `.io`**. Configurable vía `WISPHUB_BASE_URL`.
- **Auth:** header `Authorization: Api-Key <clave>`. La clave se genera en Lista de Personal → "Generar Mi APIKey", y **hereda los permisos del usuario** que la generó (Lista de Clientes, Lista de Facturas, Registrar Pagos…).
- Todas las respuestas de lista son paginadas: `{count, next, previous, results}`, con `limit` y `offset`.

**Endpoints usados (verificados contra la API real, julio 2026):**

| Uso | Endpoint | Nota |
|---|---|---|
| Cliente por cédula | `GET /api/clientes/?cedula=` | Búsqueda exacta. |
| Cliente por ID | `GET /api/clientes/?id_servicio=` | **No** se usa `/api/clientes/{id}/`: ver abajo. |
| Facturas de un cliente | `GET /api/facturas/?cliente=<usuario>` | **El filtro es el `usuario`, no el ID.** Ver abajo. |
| Ticket | `GET /api/tickets/{id_ticket}/` | |
| Registrar pago | `POST /api/facturas/{id_factura}/registrar-pago/` | Cuerpo: `{total_cobrado, accion, forma_pago, referencia, fecha_pago}`. `accion`: `0` solo registra, `1` registra y reactiva el servicio. |

**Dos trampas que costaron un diagnóstico y conviene no volver a pisar:**

1. **`/api/clientes/{id}/` (detalle) devuelve campos DISTINTOS de `/api/clientes/` (lista).** El detalle trae `facturas_pagadas` pero **no** `estado_facturas`, `saldo` ni `fecha_corte` — justamente los que necesita Soporte. Por eso ambas consultas de cliente usan el endpoint de lista con filtro: misma forma, una sola lista blanca.

2. **`GET /api/facturas/?cliente=` espera el `usuario` del cliente** (formato `nombre-completo@empresa`), **no** el `id_servicio`. Pasarle el ID devuelve `count: 0` en silencio, y cualquier parámetro mal escrito (`id_servicio`, `cedula`, `search`…) es **ignorado**: el API responde con las 8.700 facturas de la empresa. Las dos fallas son silenciosas y producen respuestas confiadamente falsas — "no tiene facturas" para todos, o las facturas de otro. Mitigación en código: buscar primero el `usuario` del cliente, y **verificar** que las filas devueltas le pertenecen antes de entregarlas.

**Otros datos útiles del spec** (para las herramientas de agregación de §12.5):

- `/api/facturas/` filtra por `estado` (1 Pendiente de Pago, 2 Pagada, 3 Cancelada, 4 En Revisión, 5 Se Transfirió), `zona`, `cajero`, `facturadas`, y rangos `fecha_emision__range_0/_1`, `fecha_vencimiento__range_*`, `fecha_pago__range_*`. **Si no se pasa filtro de fecha, aplica por defecto los últimos 3 meses de emisión.**
- `/api/clientes/` filtra por `estado` (1 Activo, 2 Suspendido, 3 Cancelado, 4 Gratis), `plan_internet`, `router`, `sectorial`, `tecnico`, `asesor`, `ciudad`, `localidad`, y variantes `__contains`. **No** tiene filtro por zona.
- `/api/tickets/` filtra por `estado` (**numérico**: 1 Nuevo, 2 En Progreso, 4 Cerrado; `?estado=Nuevo` devuelve 0 sin error), `fecha_creacion_0/_1` y `mis_tickets`. Volumen real: 268 nuevos, 13 en progreso, 2.255 cerrados.
- **`/api/tickets/` NO tiene filtro por cliente.** Probados 8 nombres de parámetro (`servicio`, `cliente`, `id_servicio`, `usuario`, `search`, `cliente__usuario`…): todos ignorados, devuelven los 2.536. El cliente tampoco expone sus tickets (`/clientes/{id}/` y `/clientes/{id}/perfil/` no tienen ningún campo de soporte; `informacion_adicional` viene vacío). Solución: filtrar por estado en el API y cruzar por cliente en código — solo los abiertos (~280, 3 páginas, ~6 s); barrer los 2.255 cerrados no vale una consulta interactiva.
- **El `next` del paginado viene en `http://`** (`http://api.wisphub.io/api/tickets/?...`). Seguirlo enviaría la clave del API en texto plano: se pagina con `offset` propio sobre HTTPS y no se sigue nunca esa URL.
- Endpoints aún no usados que sirven al norte: `/api/clientes/{id}/saldo/`, `/api/zonas/`, `/api/plan-internet/`, `/api/staff/`, `/api/gastos/`.
- Sandbox: `https://sandbox-api.wisphub.net` (según doc; no probado).

**Trampa nueva, encontrada al integrar SmartOLT (agosto 2026):** el endpoint de ping (`POST /clientes/{id}/ping/`) usaba una `interfaz` tomada de `interfaz_lan` del cliente. Si ese campo está **vacío**, no hay problema (caso normal, documentado arriba). Pero si está **poblado con un valor que ya no corresponde** a ese equipo, el ping falla con `"input does not match any value of interface"` — mismo síntoma que "el equipo no responde", pero es un dato de WispHub desactualizado, no una falla real de red. Se decidió dejar de mandar `interfaz` del todo: `arp_ping=false` sin interfaz ya pinguea bien (verificado), y no depender de que ese campo esté siempre bien cargado evita esta clase de falso negativo silencioso.

### 7.7 Notas de integración con SmartOLT

SmartOLT es donde el ISP administra las ONUs autorizadas en la OLT de fibra — se integró (agosto 2026) para convertir el diagnóstico ciego de conectividad (antes solo `ping_cliente`) en uno concluyente: distinguir equipo sin energía, sin señal óptica, señal débil o equipo sano. Documentación completa y verificada en vivo: `.claude/skills/smartolt-api/SKILL.md`.

**Auth:** header `X-Token: <api_key>` (no `Authorization`, no `Bearer`) — distinto de WispHub, por eso `Herramienta` tiene un campo `auth_header` configurable, no fijo en `nucleo/`.

**El identificador es la misma llave que WispHub.** `sn_onu` (WispHub) funciona directo como `unique_external_id` de SmartOLT, sin traducción — confirmado con el método del valor imposible. Cubre el **68%** de los clientes activos: el resto no tiene `sn_onu` cargado en WispHub, y para esos el diagnóstico cae al camino alternativo (preguntar por las luces del equipo). Un script de backfill (`cli/proponer_sn_onu.py` + `cli/aplicar_sn_onu.py`) cruza el nombre del cliente contra el nombre de la ONU para proponer candidatos — aplicado en producción, subió la cobertura al ~93%, con 286 casos que quedaron para revisión manual por ambigüedad o falta de candidato.

**Límite de tasa:** 1.000 llamadas/hora (confirmado por cabecera `X-RateLimit-*`, no por documentación de terceros — una búsqueda inicial daba 15/hora, que resultó ser la cifra de un caso de uso masivo distinto).

**El reinicio de ONT no pide aprobación humana — decisión explícita del cliente.** En su lugar, precondiciones en código (`Herramienta.exige_previas`): solo se ejecuta si la señal y el ping ya dieron resultado favorable **en esa misma conversación**, mirando siempre la llamada más reciente (una señal buena hace tres mensajes que después empeoró no cuenta). Mismo principio de RNF-02 (seguridad en código, no en el prompt) aplicado a una acción de escritura, no solo a la lectura de PII.

**Tiempos de recuperación, medidos en vivo — dos números que no hay que confundir:** el estado de SmartOLT (`onu_status`) tarda ~6 minutos en reflejar que la ONU volvió a estar en línea (el reregistro GPON completo). El equipo responde a un **ping real** mucho antes, ~73 segundos — y ese es el número que le importa al cliente. El texto que promete algo al cliente usa el segundo, no el primero.

**El código calcula, el modelo compone (ver §12.5), aplicado también acá:** los umbrales de señal óptica (G-GO-04: -8 a -25 dBm aceptable) y la traducción de la causa de caída (`dying-gasp` → sin energía eléctrica; `LOSi/LOBi`/`LOFi` → falla óptica) se calculan en código (`Herramienta.veredictos`/`Herramienta.mapeos`, genéricos en `nucleo/`), nunca los interpreta el modelo sobre el dato crudo en inglés.

---

## 8. Roadmap y decisiones

**Las fases 0–6 del plan original están cumplidas** (tabla de abajo, que queda como historia). **Lo que sigue son las cuatro olas de §8.17**, resumidas en §4.2. Las subsecciones §8.1–§8.17 registran, en orden de fecha, cada pieza construida y cada decisión con su evidencia.

| Fase | Entregable | Estado |
|------|-----------|--------|
| **0** | Prototipo de soporte en consola contra WispHub | ✅ Hecho |
| **1** | Consolidar soporte: prompt de asesor, filtro PII, consulta por cédula | ✅ Hecho |
| **2** | Identidad de área; parametrizar herramientas y filtros por rol | ✅ Hecho — login real ya existe (JWT vía BottleCRM), ver §8.1 |
| **3** | Replicar patrón a Facturación y Técnica | ✅ Catálogo definido y verificado — Técnica ahora incluye SmartOLT (lectura de red + reinicio de ONT, ver §7.7), no solo WispHub |
| **4** | Generación de informes + exportación (Excel/PDF) | ✅ Excel y PDF (ver §8.4) |
| **5** | Interfaz web interna (reemplaza la consola) | ✅ En gran parte hecho — ver §8.1 |
| **6** | Auditoría/logs y despliegue | ✅ Auditoría (§8.2) · en producción desde agosto 2026 en un VPS con Dokploy (§9), no on-premise |

---

### 8.1 Estado de la Fase 2 — qué quedó hecho y qué no

**Hecho.** El motor está parametrizado por área: `construir_system(area)`, `herramientas_de(area)` y `campos_de(area, herramienta)`. El mismo cliente devuelve distintos campos según quién pregunte (verificado contra la API real, 54 campos crudos):

| Área | Campos | Ve |
|---|---|---|
| Soporte | 15 | Identidad, contacto, servicio, estado de pago |
| Técnica | 16 | Identidad, servicio, **red** (IP, MAC, ONU, antena, router) |
| Facturación | 16 | Identidad, contacto, pago, **precios** |
| Administración | 7 | Estado y servicio, **sin PII** |

El control es doble y se aplica en código: una herramienta que no está en `herramientas` del área no se le muestra al modelo **y** se rechaza si igual la invoca; una que no tiene entrada en `campos` no devuelve nada (fail-closed). Ambas condiciones se verifican; no alcanza con una.

**Credenciales: ningún área.** `password_servicio`, `password_cpe`, `password_router_wifi`, `password_ssid_router_wifi` y `usuario_router_wifi` están fuera de todas las listas, incluida Técnica. Un técnico que necesite una credencial la saca de WispHub; pasarla por el modelo no le ahorra un paso y la deja escrita en el historial de la conversación.

**Hecho también (agosto 2026, corrige lo que decía este párrafo antes):** identificación real, no elegir un área de una lista. `django-crm/frontend/src/hooks.server.js` implementa login con JWT emitido por BottleCRM (access + refresh token rotado, membresía de organización, `locals.user`/`locals.profile.role`) — es la app web la que gatea cada ruta (`redirect` a `/login` sin sesión). Sobre esa identidad real hay una capa de autorización propia del asistente: `asistente.tenant_users` mapea `profile_id` (el perfil real del CRM) → los agentes/roles que un ADMIN le asignó (`/agentes/asignaciones`, `persistencia.agentes_de_colaborador()`). `POST /chat` resuelve el rol a partir de ese `profile_id` — nunca lo manda el cliente — y es **fail-closed**: sin asignación, `403` ("Todavía no tienes ningún agente asignado"), no cae a un rol por defecto. Un colaborador con Soporte y Facturación asignados los ve fusionados en un solo turno, sin elegir a cuál le habla.

**Sigue sin resolver:**

- **Una sola clave de API para todos.** La clave de WispHub pertenece a un usuario del staff y hereda sus permisos, así que WispHub ve todas las consultas como si fueran de esa misma persona. **La separación por área es nuestra, no de WispHub.** Para que el control fuera real de punta a punta harían falta claves por colaborador.
- **La identidad del colaborador no queda en la fila de auditoría misma** — ver el matiz en §8.2: es recuperable, pero indirecto.

### 8.2 Auditoría (RF-13) — implementada, en base de datos (corrige la versión anterior de esta sección)

**Esta sección describía un archivo `auditoria.log` en JSON que ya no es como funciona el motor multi-tenant.** Ese archivo solo lo sigue escribiendo `soporte_wisphub.py`, el prototipo de referencia de un solo tenant (ver §11) — nunca `nucleo/`. La auditoría real es una fila en Postgres por **acceso a datos** (ejecución de herramienta), no por mensaje: `asistente.tool_calls`, insertada por `persistencia.registrar_llamada_herramienta()` y mostrada en el panel "Ver proceso" de `/conversaciones`.

Columnas: `organization_id`, `conversation_id`, `herramienta`, `parametros` (enmascarados), `rol_solicitante`, `exito`, `n_registros`, `codigo_error`, `duracion_ms`, `es_escritura`, `creado_en`.

**Qué NO se registra:** ningún dato devuelto. Ni nombre, ni email, ni dirección, ni IP, ni plan. *Un log de auditoría que copia los datos que vigila deja de ser un control y pasa a ser una segunda base de datos sin proteger.*

**Enmascaramiento — más simple y más parejo de lo que decía esta sección antes.** `motor.py::_enmascarar()` no distingue por tipo de campo ni por largo del identificador: **todo** argumento de más de 4 caracteres se trunca a sus últimos 4 con el prefijo `...` (`"1044601347"` → `"...1347"`), sin importar si es cédula, teléfono o un ID de ticket de 5 dígitos. La afirmación anterior de que "los IDs cortos —ticket (5), factura (6)— se conservan" era falsa: con esta regla, cualquiera de más de 4 caracteres se enmascara igual.

**La identidad SÍ queda registrada — indirecta, no ausente.** Para los flujos disparados desde la web (`/asistente`, `/configuracion-guiada`), el frontend resuelve `profile_id` server-side (nunca del cliente, ver `routes/api/asistente/+server.js`) y manda `identificador_sesion: locals.user.id` — el motor lo guarda como `usuario_externo` de la conversación. Es decir: la conversación entera queda atada al colaborador real, no solo al área. Lo que falta es más chico que "no hay registro de quién": `asistente.tool_calls` guarda `rol_solicitante` (el rol, ya fusionado si el colaborador tiene varios asignados), no el `profile_id` como columna propia — para saber qué colaborador ejecutó una herramienta puntual hay que cruzar por `conversation_id` contra `conversations.usuario_externo`, no viene en la misma fila. Sumar esa columna (`profile_id` en `asistente.tool_calls`) es directo y queda como pendiente concreto.

**Pendiente real, distinto del que decía esta sección:** no hay política de retención/purga sobre `asistente.tool_calls` (antes decía "rotación del archivo", que ya no aplica — es una tabla, no un archivo).

### 8.3 Métrica de tasa de escalamiento (agosto 2026)

`cli/reporte_escalamiento.py` — cuántas conversaciones de los últimos N días terminaron en un humano, y por qué motivo (`asistente.conversations.motivo_escalamiento`), agregado en SQL.

Nace de un hueco concreto: el 15/08/2026 se agregó `escalamiento.intentar_resolver_antes` (una vuelta extra antes de escalar, ver `tests/test_escalamiento_paciente.py`) después de que un cliente escalara en su primer mensaje sin ningún diagnóstico intentado. El cambio se validó mirando dos conversaciones a mano — sin este reporte no había forma de saber si funcionaba sobre la población real. Mismo concepto que la "tasa de escalada" que Intercom Fin reporta como métrica de primera clase (investigado agosto 2026 comparando este proyecto contra Sierra, Decagon e Intercom Fin — ver también la guardia de salida en §7.4, del mismo relevamiento).

```
py -3.13 cli/reporte_escalamiento.py --tenant rapilink --dias 7
```

### 8.4 Informes exportables (RF-12, agosto 2026) — Excel y PDF

Antes de esto no existía ningún camino para generar un archivo real desde una conversación: `informe_materiales` (el único intento de "informe") es tipo `batch` y ni siquiera tiene ejecutor en `motor.py` — solo corre como script manual. RF-12 seguía sin cumplirse.

**Cómo funciona.** Una herramienta `tipo: agregado` marcada `exportable: true` (`nucleo/config/schema.py::Herramienta`) ofrece al modelo un argumento extra, `formato: texto|excel|pdf`. Si el colaborador pide explícitamente un archivo, `nucleo/herramientas/informes.py` (`generar_excel()`/`generar_pdf()`) toma el **mismo** dict que `agregado.ejecutar()` ya calculó (`total`, `desglose`, `interpretacion`) y lo vuelca al formato pedido — el código sigue calculando (PRD §12.5), esto solo cambia el empaque. `motor._GENERADORES_INFORME` mapea cada `formato` a su función y su mime; agregar un tercer formato es una entrada más en ese diccionario, no una rama nueva de lógica. PDF usa `reportlab` (pure-Python, sin dependencias de sistema — a diferencia de `weasyprint`, que necesita Cairo/Pango y complicaría la imagen de Docker). El modelo nunca ve los bytes del archivo, solo un identificador para poder mencionarlo — y su propia descripción le prohíbe explícitamente mostrar ese identificador al colaborador, porque no significa nada para una persona y el archivo ya aparece como adjunto en la conversación sin que haga falta.

**Restricción de arquitectura real, no cosmética.** `motor.py::responder()` corre **antes** de que exista `conversation_id` (se resuelve recién en `api.py`, al persistir el turno) — y `asistente.media` exige `conversation_id not null`. Por eso `responder()` devuelve un tercer valor, `medios_pendientes`, con el mismo patrón que ya usa `registro_herramientas` para la auditoría: el archivo se genera durante el turno, pero se guarda en `api.py` una vez que el conversation_id existe.

**Dos identificadores de `asistente.media`, no confundir.** `id` (la clave primaria, generada por Postgres) es la que usa el flujo existente de fotos de WhatsApp — no se conoce hasta después del INSERT. Un archivo generado por el motor necesita poder referenciar su propio identificador *antes* de que la fila exista, así que usa la columna `media_id` (texto, `unique(organization_id, media_id)`), elegida por código. Confirmado en vivo (17/08/2026) que confundir las dos —la misma trampa de "dos catálogos con la misma forma" que ya costó tiempo con zona/router de WispHub— hacía que el archivo se generara pero fuera irrecuperable con el identificador que el modelo mencionaba.

**La entrega no necesitó tocar el frontend.** El visor de conversaciones (`/conversaciones/[id]`) ya tenía una rama genérica para adjuntos que no son foto ni audio (enlace con ícono y tamaño en KB), unida por `mensaje_id` — el mismo mecanismo que ya muestra las fotos que manda un cliente. Un archivo generado por el motor pasa por el mismo camino sin ningún cambio de UI.

Guardas: `tests/test_informes.py` (el archivo refleja exactamente lo que el agregado calculó, sin inventar ni redondear — Excel y PDF, este último leído de vuelta con `pypdf` solo para el test, no es dependencia del motor) y el caso dorado "pedido explícito de reporte descargable llama al agregado" (`evaluacion/rapilink.casos.yaml`). Primer caso dorado con un rol **colaborador** (`administracion`), no `cliente_final`.

`contar_clientes`, `contar_facturas` y `contar_tickets` están marcadas `exportable`, en Excel y PDF, verificado en vivo contra producción. Al mismo tiempo se corrigió `contar_facturas.agrupar_por: zona`, que estaba declarado pero nunca podía funcionar (`zona` era `tipo: id`, y el motor de agregados solo agrupa catálogos cerrados `tipo: enum`) — se pasó a `enum` con las 5 zonas reales de WispHub, verificadas con el método del valor imposible.

### 8.5 Asistente de configuración guiada (agosto 2026)

CLAUDE.md ya lo pedía: *"la próxima empresa que se conecte no debería necesitar una sesión de código para algo que ya se resolvió una vez"*. Hasta ahora, conectar un sistema nuevo era 100% trabajo de un desarrollador: sondear la API a mano (`cli/sondear_api.py`), verificar cada filtro con el método del valor imposible, escribir el YAML, aplicarlo. Este rol (`configuracion_guiada`, gateado a ADMIN en la capa web) hace lo mismo pero conversando con un colaborador — sin que deje de sondear de verdad ni de exigir aprobación humana.

**Dos herramientas nuevas, quinta y sexta excepción a "el modelo nunca propone argumentos libres"** (las anteriores: `campo_busqueda` de verificar identidad, `confirma` de confirmar identidad, `area` acotada de derivar rol):

- `sondear_api` (`Herramienta.sondea_api`): hace un GET real contra una URL que el ADMIN describe, y devuelve un resumen (`count`, `campos_disponibles`, hasta 3 filas de muestra) — nunca el volcado completo.
- `proponer_herramienta` (`Herramienta.propone_herramienta`): guarda un borrador de `Herramienta` en `asistente.herramientas_propuestas`, `estado='pendiente'`. Nunca se activa sola.

**La superficie de ataque nueva, y cómo se cerró.** Es la única parte del proyecto que llama a una URL no verificada de antemano — eso es SSRF (Server-Side Request Forgery): sin control, un ADMIN (o una cuenta comprometida) podría hacer que el servidor "sondee" su propia red interna — el motor, el pooler de Postgres, o el endpoint de metadata de la nube (`169.254.169.254`, que en AWS/GCP/Azure expone credenciales sin autenticación). `nucleo/herramientas/sondeo.py` bloquea: solo `https`, y resuelve el host rechazando cualquier IP que caiga en un rango privado/interno/de enlace local (RFC 1918, loopback, link-local). Límite conocido y dejado escrito en el propio módulo: hay una ventana de DNS rebinding entre la verificación y la conexión real; el riesgo residual es bajo (solo lo dispara un ADMIN ya autenticado) pero no es cero.

**La clave de la API nueva nunca toca al modelo.** `sondear_api` recibe `auth_ref` — el NOMBRE de un secreto que el ADMIN ya guardó desde la pantalla de Secretos (cifrado, patrón ya existente) — y lo resuelve server-side. Enviar la clave completa a través del chat la mandaría a DeepSeek como parte de la conversación, exactamente el tipo de exposición de credenciales que el resto del proyecto evita.

**`nucleo/config/editor.py` decía explícitamente que crear una herramienta "sigue siendo trabajo de código... esa superficie es sensible en seguridad".** Esto no relaja esa regla, la resuelve distinto: la preocupación nunca fue "una pantalla", fue "sin verificar y sin que un humano lo revise". Las dos garantías siguen intactas — nada llega al catálogo real sin pasar por el sondeo (evidencia auditable, guardada junto con la propuesta) y sin que un ADMIN apruebe el borrador exacto desde `/configuracion/propuestas/<id>/aprobar`. `editor.aprobar_herramienta_propuesta()` valida contra el mismo esquema que todo lo demás — un borrador mal armado se rechaza con el error específico, no se cuela.

**Verificado en vivo, no solo en el test unitario.** Primer intento real: el modelo propuso `tipo: catalogo` (no existe) sin `roles_permitidos` (obligatorio) — la aprobación lo rechazó correctamente, con el error exacto de Pydantic. Se afinó el prompt del rol con un ejemplo concreto de la forma exacta del esquema, y el segundo intento (sondear el catálogo de zonas de WispHub, sin filtros) produjo un borrador válido de punta a punta: sondeo real → propuesta con evidencia → aprobación → herramienta viva en el catálogo. Retirada después de verificar — era una prueba, no un pedido real de Rapilink.

Guardas: `tests/test_sondeo.py` (bloqueo SSRF contra IPs y hostnames reales, no solo la lógica en abstracto) y `tests/test_configuracion_guiada.py` (un borrador mal armado —incluidos los dos errores reales vistos en vivo— se rechaza antes de tocar el catálogo).

**Pantalla web** (agosto 2026): `/configuracion-guiada`, entrada "Conectar sistema nuevo" en Administrar (solo ADMIN, oculta del menú y con `redirect` en el `load()` para cualquiera más). Chat a un lado — mismo patrón que el simulador de WhatsApp — y panel de propuestas pendientes al otro, con Aprobar/Rechazar por propuesta — mismo patrón que la cola de revisiones de `/manual`. Las cuatro rutas server-side (`/api/configuracion-guiada` y sus tres sub-rutas de propuestas) repiten el gate `locals.profile?.role !== 'ADMIN'` que ya usa `/api/agentes`, en vez de confiar solo en que el menú esté oculto.

### 8.6 Escritura de tickets con aprobación humana real (`aprobacion_humana`, agosto 2026)

Primer caso concreto de escritura donde el propio colaborador de soporte propone la acción, no un ADMIN: crear un ticket, responder uno existente, o cambiarle el estado — directo desde WispHub, a partir de la documentación oficial de sus endpoints (`POST /api/tickets/`, `POST /api/tickets/{id}/respuesta/`, `PUT /api/tickets/{id}/`).

**Por qué no se reusó `requiere_confirmacion`.** Ese campo existe desde antes y el validador lo *fuerza* a `true` en toda herramienta de escritura (`if not solo_lectura and not requiere_confirmacion: raise ValueError`) — pero nunca se aplicó en tiempo de ejecución (`motor.py` no lo mira). Herramientas ya en producción y deliberadamente autónomas (`registrar_pago`, `activar_catv`, `crear_tag_crm`) lo llevan puesto solo para pasar la validación. Convertirlo en un gate real las hubiera frenado a todas de un día para el otro, sin que nadie lo pidiera. Por eso el gate nuevo es un campo separado y opt-in: `Herramienta.aprobacion_humana`, con su propia regla de coherencia (no tiene sentido en una herramienta `solo_lectura`).

**Actualización 21/09/2026 (M06-A): las acciones irreversibles exigen aprobación humana atada a la acción.** Decisión de negocio: `registrar_pago` (R4) y `reiniciar_ont`, `activar_catv`, `cambiar_tipo_onu` (R3) exigen aprobación humana obligatoria. Se marcan `Herramienta.irreversible` y salen **solo** por `frontera.critica()`, que exige en orden: tenant → kill switch → etapa de Autonomía 2 (+B-7) → autorización granular (+nivel) → **aprobación persistida y atada** a tenant + herramienta + origen + huella canónica de los argumentos (`nucleo/seguridad/aprobacion.py`) → auditoría → permiso → idempotencia → último metro (`frontera.exigir` vuelve a comparar la huella contra lo que sale). Una irreversible que llegue al ejecutor por cualquier otro camino (conversación, panel, ruta de servicio, ejecutor directo) no sale.

Una primera versión dejó las R3 sin gate porque la cola de aprobación no revalidaba las condiciones previas, no creaba la verificación posterior y había un defecto que registraba una verificación sobre una acción solo propuesta. Se corrigió el **mecanismo**, no la decisión: al aprobar se vuelven a **medir** las previas (fallan cerradas), la verificación se anota contra la conversación de origen (sin conversación no se aprueba), y una propuesta ya no deja verificación pendiente. Diferencias de conducta a tener presentes: (1) el kill switch **sí** frena una irreversible aprobada — `humana()` sigue sin mirarlo para todo lo demás; (2) la aprobación se persiste **antes** del efecto con compare-and-set, y si una barrera la frena queda `aprobada` con el código del bloqueo, sin reintentarse; (3) `fecha_pago` se fija al proponer; (4) al cliente nadie le avisa cuando se aprueba: se entera en su siguiente mensaje, por la verificación. `agregar_promesa_pago` (R4) queda con su aprobación anterior, no atada: no estaba en la decisión. Detalle en `M06-A_FRONTERA_AUTORIZACION.md`; las guardas son `tests/test_m06a_gate_critico.py` y `tests/test_m06a_frontera_autorizacion.py`.

**Actualización 21/09/2026 (M06-B): techo de autonomía por niveles.** El kill switch sigue siendo binario (¿puede actuar sola?); lo acompaña un **techo** por empresa (¿hasta qué nivel?): 0 observar · 1 recomendar · 2 coordinar · 3 ejecutar autorizado. Tope de política global: 3, constante del núcleo (el 4 de M09-J, "crítico, siempre humano", lo gobierna el gate de irreversibles, no un número). Es el mismo `asistente.nivel_autonomia` de Autonomía 2, ahora consultado como paso propio de la frontera justo después del kill switch (`nucleo/seguridad/techo.py`) y leído en un solo lugar. **Acota, nunca autoriza**: una acción que lo pasa sigue necesitando etapa, autorización granular, aprobación si corresponde, idempotencia y último metro. Falla cerrado sin asumir nivel (sin fila, inválido, ilegible, de otra empresa → no ejecuta; antes "sin fila" se leía como 0). Cada herramienta exige un nivel (`Herramienta.nivel_autonomia`); ninguna lo declara todavía, así que el efectivo es el de siempre: 0 lectura, 2 escritura. Solo lo mueve `autonomia_operador` vía `cli/autonomia.py --techo N --desde M`, con compare-and-set y cada intento auditado en `asistente.techo_autonomia_intentos`. De paso se cerró un hueco: una herramienta con `aprobacion_humana` (p. ej. `agregar_promesa_pago`) ya no puede salir por la puerta autónoma. Detalle en `M06-B_TECHO_AUTONOMIA.md`.

**Actualización 21/09/2026 (M06-C): aislamiento de la autorización y aprobación R4 completa.** `asistente.autorizacion_herramienta` y `asistente.ejecucion_autonoma` tenían GRANTs pero no RLS; ahora tienen RLS forzada por organización con el mismo patrón que el interruptor y el techo (el runtime lee autorizaciones y escribe su bitácora solo de su empresa; el operador autoriza y lee solo la suya). `agregar_promesa_pago` pasa a la puerta crítica (`irreversible`): todo R3 y R4 va atado. Y toda aprobación atada lleva un **sello** (hash de tenant, organización, herramienta, origen, huella y aprobador) escrito al aprobar y recalculado al ejecutar: antes el origen y el tenant solo se exigían "no vacíos", ahora se comparan. Detalle en `M06-C_AISLAMIENTO_Y_PROMESA.md`.

**El mecanismo, genérico — no específico de tickets.** Cuando el modelo llama una herramienta con `aprobacion_humana: true`, `motor.py` no ejecuta nada contra la API externa: resuelve los argumentos (misma `_resolver_argumentos()` que usa la ejecución normal — filtros verificados, argumentos fijos, fechas automáticas, inyección de sesión) y guarda la propuesta en `asistente.acciones_propuestas` (`estado='pendiente'`), con un resumen legible (`Herramienta.plantilla_resumen`, ej. `"Crear ticket '{asunto}' para el servicio {servicio}"`). Al modelo le vuelve una instrucción explícita de no confirmar que ya se hizo. Un humano aprueba o rechaza desde `/acciones/propuestas` (tres endpoints nuevos en `nucleo/canales/api.py`); solo al aprobar se ejecuta de verdad, vía `motor.ejecutar_accion_aprobada()`, contra la herramienta HTTP real del catálogo. Aprobar registra el resultado (éxito o error de la API) pero el estado queda `'aprobada'` en ambos casos — aprobar es "un humano autorizó la intención", no "necesariamente salió bien".

**`espejar_campos` (nuevo, genérico).** WispHub pide el mismo valor duplicado en dos campos (`asunto`/`asuntos_default`, `departamento`/`departamentos_default`) — capricho de su API, no algo que el modelo deba resolver ni que amerite lógica especial. `Herramienta.espejar_campos: {origen: destino}` copia el valor ya resuelto de un campo a otro, como paso final de `_resolver_argumentos()`.

**El catálogo de `asunto` es un enum cerrado, no texto libre.** `crear_ticket` obliga a que el modelo elija una de las ~31 opciones reales de WispHub (`filtros_verificados.asunto`, tipo enum) — mismo mecanismo que ya filtraba parámetros de consulta, reusado para el cuerpo de un POST, porque `_resolver_argumentos()` termina siempre en el mismo diccionario `argumentos` sin importar el método HTTP.

**Verificado en vivo de punta a punta (19/08/2026), no solo con las guardas de esquema.** Contra el cliente de prueba (`servicio` 6555, "PRUEBA TEMPORAL"): `crear_ticket` propuso, quedó pendiente, se aprobó y creó el ticket real `#90354` (estado Nuevo, técnico resuelto por nombre vía `consultar_tecnicos`); `responder_ticket` agregó una respuesta real; `actualizar_estado_ticket` lo cerró. Los tres pasaron por el ciclo completo propuesta → `asistente.acciones_propuestas` → aprobación → escritura real, sin atajos.

**Ese mismo intento encontró un hueco real en la documentación de WispHub — y en el motor.** `POST /api/tickets/` rechazó el primer intento con `400`: exige `estado` y `tecnico`, ninguno marcado como obligatorio en la documentación oficial. `estado` se resolvió fijándolo en código (`argumentos_fijos`: todo ticket nuevo nace "Nuevo") pero `tecnico` es una decisión real del modelo — y ahí apareció el hueco más serio: `motor.py` mandaba `"required": []` fijo al esquema de function-calling para **toda** herramienta, sin una sola excepción, así que no había forma de decirle al modelo que un campo era obligatorio. Se agregó `Herramienta.requeridos` (`nucleo/config/schema.py`) — lista de claves de `filtros_verificados` que sí entran al `required` real que ve el modelo — y se verificó que el modelo, con ese único cambio, resolvió `tecnico` por nombre sin que se lo pidieran explícitamente. Detalle completo, incluidos los payloads exactos, en la skill `wisphub-api`.

### 8.7 Herramientas de facturas — detalle, formas de pago, promesa de pago, y un bug real corregido (agosto 2026)

A partir de la documentación oficial de WispHub para `/api/facturas/` pegada por el usuario, se decidió qué construir y qué no: `consultar_facturas` y `registrar_pago` ya existían; se agregaron `consultar_factura_detalle` (una factura por ID, con sus artículos), `consultar_formas_pago` (catálogo, para resolver `forma_pago` por nombre) y `agregar_promesa_pago` (con `aprobacion_humana: true`, mismo mecanismo que las herramientas de tickets). Deliberadamente **no** se construyeron `crear_factura` (genera un documento contable con prorrateo e impuestos — le corresponde al motor de facturación de WispHub, no a este asistente), `DELETE /api/facturas/{id}/` ni el borrado masivo (`/facturas/eliminar-facturas/`, hasta 500 por request) — mismo criterio que ya excluye el borrado de clientes: ninguna herramienta de este catálogo expone destrucción de datos.

**`registrar_pago` estaba roto en producción, y nadie lo había notado.** No declaraba `filtros_verificados`: el modelo no tenía forma de decirle a qué factura se refería, así que `url_de()` nunca podía resolver el marcador `{id}` del endpoint (`/api/facturas/{id}/registrar-pago/`) y la llamada fallaba siempre con `ErrorHerramientaHttp` — sin caso dorado ni prueba en vivo que lo hubiera ejercitado hasta ahora. Se corrigió y se verificó con un pago real: factura de prueba `#143512` pasó de "Pendiente de Pago" a "Pagada", con `forma_pago`, `referencia` y `total_cobrado` reflejados — confirmado leyendo la factura de nuevo desde la API, no solo confiando en la respuesta del POST.

**Otro hueco de documentación, en dirección opuesta al de los tickets.** `POST /api/facturas/{id}/registrar-pago/` rechazó el primer intento real con `400 {"fecha_pago": ["Este campo es requerido."]}`, pese a que la doc la marca opcional ("solo tiene efecto con un permiso especial"). Se resolvió con `fechas_automaticas` (ya existía, para tickets) — pero ese mecanismo tenía el formato de fecha **hardcodeado** a `DD/MM/AAAA` (lo que exige WispHub en tickets) como una constante de `motor.py`, con un comentario propio que ya anticipaba el problema: *"si aparece otro con un formato distinto, esto pasa a ser un campo de config en vez de una constante"*. Este fue ese caso: `registrar-pago` exige `YYYY-MM-DD HH:mm`. Se agregó `Herramienta.formato_fechas_automaticas` (default = el formato de tickets, así que ninguna herramienta existente cambió de comportamiento) y `registrar_pago` declara el suyo propio.

**Y un tercer hueco, en `POST /api/promesa-pago/`**: la doc marca `id_factura` como requerido, pero el serializer no lo valida — un valor imposible (`999999999`) no generó error junto con los demás campos vacíos. Se forzó igual vía `Herramienta.requeridos`: no hay que confiar en que la API vaya a rechazar lo que falte, sobre todo cuando ya se demostró que no siempre lo hace. El formato de fecha del ejemplo oficial (`fecha_limite: "2022/08/26"`, con barras) también estaba mal — la API real exige guiones (`YYYY-MM-DD`), confirmado con un `400` de formato real antes de acertar.

Verificado en vivo: `consultar_factura_detalle` y `consultar_formas_pago` funcionaron directo contra la factura y el catálogo reales; `agregar_promesa_pago` se probó con un `POST` real exitoso (antes de que la factura quedara pagada por la prueba de `registrar_pago`) y, por separado, se confirmó que `_resolver_argumentos()` arma el payload exacto que la API acepta. Guarda nueva en los casos dorados: uno confirma que `consultar_factura_detalle` no inventa el total, y otro que el modelo no propone una promesa de pago sobre una factura que ya está saldada — verificado que razona sobre el estado antes de proponer, no que llama a ciegas.

### 8.8 Rol `ventas` — el primer `cliente_final` que no verifica identidad (agosto 2026)

Nace de un bug real visto en el simulador: un colaborador escribió *"para solicitar un servicio"* y el router pidió cédula de inmediato. Un prospecto (todavía no cliente) nunca iba a pasar esa verificación — genuinamente no está en WispHub. Antes de esto, "instalaciones nuevas" derivaba ciego a un colaborador humano; el flujo real de la empresa (confirmado por el usuario, con captura de pantalla de un ticket real) es: alguien escribe pidiendo contratar, un humano confirma cobertura por barrio y comparte un formulario externo (datos, documentos, firma) que termina creando un ticket sobre un cliente placeholder ("INSTALACIONES-NUEVAS") en WispHub. El rol `ventas` reemplaza la primera parte de esa conversación — calificar el interés, chequear cobertura, contestar planes y precios reales — sin tocar la parte de captura de documentos/firma, que sigue siendo el mismo formulario externo de siempre.

**Decisión de diseño, después de descartar la alternativa:** se evaluó que el router reconociera la intención ("quiero contratar") y saltara la verificación desde el primer mensaje, pero el modelo se resistió a esto de forma consistente en varias reescrituras del prompt (probado en vivo, múltiples corridas) — tiene un sesgo fuerte hacia "pedir un identificador antes de ayudar con cualquier trámite de cuenta". Se volvió al diseño más simple, alineado con el proceso real de la empresa: **el router siempre intenta verificar primero**, sin excepción por intención. Si la búsqueda no encuentra a nadie, dos señales guían el resto: (1) puede ser un simple error de tipeo — se da un reintento antes de asumir otra cosa; (2) si la persona confirma explícitamente que no es cliente, recién ahí se deriva a `ventas`. Un cliente actual pidiendo sumar OTRO servicio sigue el mismo camino de verificación que cualquier otro trámite — la excepción es solo para quien genuinamente no está en el sistema.

**Dos bugs de código reales, no de prompt, encontrados en el camino:**

1. **El gate de ejecución no conocía `exige_verificacion` (campo nuevo, `Rol.exige_verificacion`, default `True`).** Se agregó el campo y se referenció en el prompt, pero el gate real en `motor.py` (`nivel_exigido`) seguía calculado solo a partir de `orientado_a == "cliente_final"`, ignorando el campo nuevo. Resultado: toda herramienta de `ventas` (incluso `contar_clientes`, sin ningún dato sensible) quedaba bloqueada con `IDENTIDAD_NO_VERIFICADA` aunque el prompt ya le hubiera dicho al modelo que no hacía falta verificar. Como ese error se excluye a propósito del registro de auditoría (es el gate de seguridad funcionando, no una falla), parecía que el modelo simplemente se negaba a llamar herramientas — costó varias rondas de reescritura de prompt antes de mirar el código y encontrar que el bloqueo era real.
2. **El mismo gate bloqueaba la propia llamada a `derivar_a_area`.** Corregido el bug anterior, `ventas` ya funcionaba una vez adentro — pero el router nunca lograba derivar ahí: `derivar_a_area` es una herramienta del rol ACTUAL (el router, que sí exige verificación), así que el gate la bloqueaba a ella también, antes de que pudiera llegar al área de destino que no la necesita. Se agregó una excepción puntual: si la herramienta es una derivación y el área de destino elegida por el modelo declara `exige_verificacion=False`, el gate la deja pasar. Sin este segundo fix, el primero no alcanzaba — el modelo podía usar `ventas` una vez adentro, pero nunca conseguía entrar.

El link fijo del formulario de contratación (`variables_tenant.VENTAS_FORMULARIO_URL`, `https://rapilinksas.co/solicitud` — confirmado por el usuario con capturas del formulario real) ya está cargado, reemplazando el placeholder inicial. El mecanismo para referenciar una variable de tenant dentro del prompt de un rol (`{CLAVE}`, sustituido en `piezas_del_system()`) es nuevo y genérico, reutilizable para cualquier dato similar en el futuro.

Verificado en vivo, de punta a punta: cobertura por localidad (`contar_clientes` con filtro `localidad`, ya existía — solo se sumó `ventas` a sus roles permitidos), precio real de un plan (`consultar_planes` → `consultar_plan_detalle`, coincide exacto con la API — el precio no viene en el listado, solo en el detalle por ID, otro hueco de documentación encontrado en el camino), y el flujo completo router → verificación fallida → confirmación → derivación real a `ventas` (no solo anunciada). Dos casos dorados nuevos, con sesión explícitamente sin verificar (el default del set ya viene verificado, y correr estos casos sin ese ajuste no probaba nada). Cargado a producción: `cli/cargar_config.py` protege contra pisar ediciones hechas desde la interfaz — comparó valor por valor contra la base (v47, sin sincronizar desde el 17/08) antes de subir, confirmó que las 14 diferencias reportadas eran todas correcciones de texto de sesiones previas nunca sincronizadas, y no una edición real desde `/agentes`.

### 8.9 La verificación se muda del router a cada especialista (agosto 2026)

El diseño de §8.8 tenía un problema real, señalado por el usuario mirando el simulador: con la verificación centralizada en el router, alguien que escribía *"tengo problemas con mi internet"* (un cliente real reportando una falla) y se equivocaba tipeando la cédula dos veces terminaba con una pregunta de ventas (*"¿ya sos cliente o querés contratar?"*) que no tenía nada que ver con lo que había pedido — porque la recuperación tras un "no encontrado" repetido no sabía distinguir un simple error de tipeo de un prospecto genuino, y ofrecía la misma salida genérica sin importar el tema original.

**El cambio de fondo, no un parche.** El router (`cliente_final`) dejó de verificar identidad: su catálogo quedó reducido a `[derivar_a_area]`, y deriva apenas entiende de qué se trata — sin esperar ninguna verificación. Cada especialista (`facturacion_cliente`, `soporte_tecnico_cliente`) ganó su propia copia de `verificar_identidad_por_cedula`/`confirmar_identidad`, y pide la cédula en su propio contexto ("para revisar tu conexión..." en soporte, distinto de facturación) — así el reintento nunca se mezcla con un tema que la persona nunca mencionó. `ventas` sigue sin exigir verificación por defecto (su interlocutor típico no es cliente todavía), pero ganó las mismas herramientas de forma opcional para el caso explícito que el usuario pidió cubrir: un cliente actual que quiere sumar un servicio nuevo a su cuenta existente.

**`Rol.deriva_verificacion` (nuevo campo), y por qué no alcanzaba con reusar `exige_verificacion=False`.** Tanto el router como `ventas` tienen `exige_verificacion=False`, pero por motivos opuestos — `ventas` porque su interlocutor típicamente no es cliente; el router porque esa responsabilidad ahora es de otro. Con un solo booleano, el router hubiera heredado el texto de prompt de `ventas` ("todavía no es cliente, no busques verificar"), que es literalmente falso para la mayoría de quien le escribe. `deriva_verificacion=True` activa un tercer bloque de texto genérico ("no verificás vos, lo hace el área a la que derivás") — sin que el núcleo tenga que nombrar ningún rol de tenant específico.

**Un segundo bug de código real, no solo de prompt, para que el router pudiera derivar sin estar verificado.** El mismo gate de `_ejecutar_derivacion` (§8.8) que se corrigió para permitir derivar HACIA un área sin verificación seguía bloqueando la llamada cuando el rol ACTUAL (ahora el router) tenía `exige_verificacion=True` — y como el router ya no tiene ninguna herramienta para subir `sesion.nivel`, quedaba en un punto muerto: nunca iba a poder derivar a ningún lado. Se resolvió poniendo `cliente_final.exige_verificacion: false` — coherente con que no le queda ninguna herramienta que gatear.

**La instrucción de reintento (`_ejecutar_verificacion`, agregada en §8.8) se simplificó, no se volvió más compleja.** Ya no presupone que el segundo "no encontrado" significa "capaz quiere contratar" — ahora pide un dato alternativo (otro documento, o el nombre completo) sin cambiar de tema, y solo si eso tampoco resuelve, ofrece escalar a un colaborador humano como salida real, no como primer reflejo. La vía de escape para un prospecto que se autodeclara "todavía no soy cliente" se mantiene, disponible desde cualquier especialista, no solo desde el router.

**Un bug de datos preexistente, encontrado al reescribir los casos dorados, sin relación con este cambio.** `consultar_plan_tv` declaraba `roles_permitidos: [cliente_final]`, pero su único consumidor real siempre fue `soporte_tecnico_cliente` (ver su `puede_consultar`) — `cliente_final` nunca lo tuvo en su propio catálogo. Quedaba sin detectar porque el guarda que lo hubiera encontrado (`test_editor_config.py`, "herramienta que se quedaría sin rol") pasaba por una coincidencia no relacionada: `cliente_final` también tenía las herramientas de verificación como exclusivas, y esas disparaban el mismo rechazo esperado por otro motivo. Al mover la verificación fuera del router, la coincidencia dejó de ocurrir y el bug real salió a la luz. Corregido.

**Un bug real en el corredor de casos dorados, encontrado al escribir el caso de "cliente actual pidiendo otro servicio".** `cli/evaluar.py` mandaba TODOS los mensajes de un caso al mismo rol declarado, sin seguir `sesion.rol_siguiente` entre mensajes — a diferencia de `atender_turno()` en producción, que sí lo hace. Cualquier caso de varios mensajes que esperara una derivación a mitad de conversación le seguía mandando los mensajes siguientes al rol viejo, y fallaba con `HERRAMIENTA_DESCONOCIDA` por un motivo que no tenía nada que ver con lo que decía probar. Corregido con la misma lógica que ya usa producción.

Tres casos dorados existentes asumían el diseño anterior (verificar antes de derivar) y se reescribieron para reflejar el nuevo: ahora afirman que el router deriva de inmediato y que es el especialista quien no entrega datos sin verificar. Verificado en vivo el escenario que motivó el cambio: *"tengo problemas con mi internet"* → deriva a soporte → pide cédula en contexto de soporte → falla dos veces → sigue pidiendo confirmación sin mencionar ventas ni escalar de entrada.

### 8.10 Catálogo de venta curado, separado del catálogo técnico (agosto 2026)

Probando `ventas` en vivo, un prospecto preguntó por "300 megas" y `consultar_planes` (el catálogo técnico de WispHub, 55 entradas) devolvió **tres** resultados distintos con ese número — variantes duplicadas y nombres legacy pensados para facturar clientes existentes, no una lista pensada para vender. Cuál de esos es el plan que de verdad se ofrece hoy es una decisión humana; dejársela al modelo (o hardcodearla en el YAML) repite exactamente el error que CLAUDE.md ya prohíbe para datos de empresa.

**`PlanVenta`/`TenantConfig.planes_venta` (nuevo, `nucleo/config/schema.py`):** lista curada de `{nombre_wisphub, localidades}` — `localidades` vacío significa "disponible en cualquier zona con cobertura"; con entradas, solo se ofrece ahí. Se filtra por la misma `localidad` que `ventas` ya le pregunta al prospecto para chequear cobertura (`contar_clientes`) — deliberadamente no por `zona`/`router` de WispHub, que son catálogos con IDs independientes que la conversación de ventas nunca toca (ver skill `wisphub-api`).

**`consultar_planes_venta` (nueva herramienta, `tipo: interno`):** no llama a ninguna API — lee `planes_venta`, filtra por localidad, listo. El modelo la llama SIEMPRE primero; `consultar_planes` (el catálogo técnico) queda reservado para resolver el ID de un plan ya confirmado por la lista curada, nunca como punto de partida. Con `planes_venta` vacío (estado inicial, real en producción hasta que el usuario cargue su lista real) la herramienta devuelve una lista vacía con una advertencia explícita, y el prompt le prohíbe al modelo caer de vuelta al catálogo ruidoso — verificado en vivo: ante "qué planes hay" sin nada cargado, dice que no tiene la lista para esa zona y ofrece confirmar con un colaborador, en vez de inventar o mostrar las 55 variantes técnicas.

Verificado con datos de ejemplo en memoria (sin tocar el archivo versionado, mientras no llega la lista real del cliente): un plan sin `localidades` aparece en cualquier zona consultada; uno con `localidades` específicas solo aparece ahí. Caso dorado nuevo cubre la degradación seria con la lista vacía; el filtrado por zona con datos reales queda pendiente de un caso dorado hasta que el tenant cargue su catálogo curado real.

---

### 8.10b TR-069 — integrado y funcionando, pero PENDIENTE de habilitación masiva (agosto 2026)

SmartOLT expone `GET /api/onu/get_onu_router_hosts/{sn}`, que devuelve los equipos conectados al router del cliente: nombre (`HostName`), si están conectados ahora (`Active`), y si entraron por WiFi (`802.11`) o por cable (`Ethernet`). Responde en 2-3 segundos, no es el endpoint pesado. Es lo único que deja ver **del lado de adentro de la casa** — hasta ahí el diagnóstico llega a la ONT y después hay que preguntar.

Resuelve exactamente los tres casos de `no_internet` que hoy solo se distinguen preguntando: falla **un aparato** (varios activos, WiFi y cable), falla **el WiFi** (solo los de cable activos), o **no hay nada conectado** (lista vacía con la ONT en línea).

**La herramienta (`consultar_dispositivos_conectados`) está construida y verificada**, con la lista blanca acotada a `HostName`, `Active` e `InterfaceType` — la MAC y la IP de cada aparato del cliente NO llegan al modelo. Se verificó contra un cliente con 11 equipos conectados: el filtro las descarta.

**Por qué queda pendiente:** de 5.329 ONUs, **solo 5 tienen TR-069 habilitado** (medido 19/08/2026), y de esas 5 dos responden con datos, una con lista vacía y **dos fallan** con `tr069_unable_to_process_command`. Habilitar TR-069 de forma masiva es una operación de red que va junto con la integración del CRM, no una decisión del asistente. Hasta entonces, las ramas que dependen de esta herramienta se van a ejercitar en el 0,1% de los clientes.

**Decisión (21/08/2026): el árbol de diagnóstico NO se apoya en TR-069.** Se diseña con lo que SÍ está disponible para todos — WispHub (estado de cuenta, ping) y SmartOLT (estado de ONU, señal, causa de caída, incidentes de red) — y el dato de dispositivos entra como confirmación *opcional* cuando existe. El respaldo cuando falla no es "no hay nadie conectado" (eso sería mentirle a alguien) sino **preguntarle al cliente**, que es como se hacía antes de tener la herramienta.

**Un fallo de TR-069 no es una lista vacía.** Está escrito en la descripción de la herramienta y es la trampa más fácil de este endpoint: tratar "no pude ver" como "no hay nada conectado" le diría a un cliente que no tiene ningún equipo cuando en realidad no se pudo mirar.

Cuando la habilitación masiva esté hecha, lo que falta es solo **volver a apoyarse en ella** en el árbol y agregar sus casos dorados — la herramienta, el filtro de campos y la normalización de la respuesta (`extraer_de` con notación de punto, y diccionarios indexados por número convertidos a lista) ya están construidos y probados.

---

### 8.10c `no_internet` — cerrado en código, con una rama que solo se confirma en una caída real (agosto 2026)

El caso quedó con **once ramas** y cada una sabe dónde termina. Cuatro se resuelven sin humano y sin visita (suspensión por mora → facturación; falla en un solo aparato; solo WiFi; equipo sano en todos los aparatos → reinicio remoto). Tres agendan visita solas (fibra cortada confirmada; sin energía con corriente confirmada y sin recuperarse; ping sin respuesta con la ONU en línea, reinicio hecho y sin MAC). Cuatro terminan en una persona a propósito, porque mandar un técnico no las resolvería.

**El atajo por evidencia** (`escalamiento.evidencia_suficiente`): cuando la red ya dijo la causa —pérdida de señal óptica, o el 1490 fuera de rango— no se le hace contestar al cliente el checklist del manual. El checklist está escrito para una persona que atiende por teléfono y en esas ramas pide datos que no existen: el 21/08/2026 exigía *"¿qué mensaje aparece en el dispositivo?"* a alguien sin ninguna conexión de la cual leer un mensaje. Solo se salta el verificador donde la evidencia viene de la **red**, nunca del relato del cliente — por eso "equipo sin energía" NO está en la lista: esa confirmación la da el cliente.

**El veto** (`escalamiento.no_agendar_si`): una caída que afecta a varios vecinos del mismo puerto se ve, desde la ONU de uno solo, **idéntica a su propia fibra cortada** — misma causa `sin señal optica`, que es justamente la evidencia que agenda sola. Sin el veto, treinta reportes de la misma caída despachan treinta técnicos a treinta casas por una falla que no está en ninguna de ellas. Vive en código, en la ruta que escribe el ticket, y no en el prompt (RNF §7.4): el modelo compone el mensaje, pero no es quien decide la escritura.

**Lo que el cliente ve de un incidente de red**: solo `es_incidente_de_red` y `desde_por_tiempos` — que su caída es general y desde cuándo, que es lo que le explica que no es su equipo. Cuántos vecinos están caídos, qué porcentaje del puerto, en qué zona y en qué caja es panorama interno de la red (mismo criterio que `olt_id`/`board`/`port`, RF-07).

**Verificado en vivo (21/08/2026)** con la ONU de prueba puesta fuera de servicio a propósito: la rama de visita produjo el **ticket 90662** en WispHub, asunto `No Tiene Internet`, con el diagnóstico real en la descripción (ONU Offline, ping 100% de pérdida, sin incidente de red, corriente confirmada, reinicio hecho). El serial llegó solo desde WispHub por la recuperación de sesión, sin sembrarlo.

Tres defectos salieron de esa corrida, ninguno visible en lo que el asistente contesta:

- **El caso quedaba colgado.** Al repreguntar por un dato del checklist se posponía la escalada, y el caso solo volvía si el modelo decidía escalar otra vez por su cuenta. Si en el turno siguiente preguntaba otra cosa, la verificación no corría nunca más: el agente le prometía un técnico al cliente en cada turno y no había un solo ticket detrás. Es la falla con la que se abrió este trabajo. Ahora el agendamiento pospuesto se retoma solo (`estado["agendamiento_pendiente"]`), y con `repreguntado_agendamiento` ya en `True` la segunda vuelta termina sí o sí: o ticket, o persona.
- **Una causa sin mapear dejaba al agente ciego.** `_aplicar_mapeos` se callaba ante un valor desconocido, confiando en que el dato crudo seguía disponible — falso justo para el rol que diagnostica, cuya lista blanca solo deja pasar `_interpretado`. La herramienta devolvía `{"ONU details": {}}`.
- **El asunto del ticket era de TV.** `argumentos_fijos` pisa cualquier valor que se le pase, así que una falla de fibra entraba como `Problemas De Tv`. Se separa en `agendar_visita_internet`, que es para lo que `agendamiento_automatico` es un mapa caso→herramienta.

**Lo que sigue sin poder verificarse:** las ramas que dependen de un estado que la cuenta de prueba no puede producir a demanda — señal fuera de rango, y la caída compartida (`no_agendar_si`). Esas están cubiertas por `tests/test_agendamiento_veto.py` sobre el historial ya filtrado, y se confirman en campo cuando ocurran. Tampoco tienen caso dorado, y no solo por el equipo: el corredor de casos dorados llama a `motor.responder`, que **no** incluye el agendamiento — esa ruta vive en el canal.

---

### 8.11 Bandeja de conversaciones — el relevo entre la IA y una persona (reescrita el 16/09/2026)

**Por qué se reescribió.** La versión anterior era una tabla de 18 funciones copiadas de Intercom, Zendesk, Front y respond.io, y tenía dos errores de método:

1. **Esos productos están hechos para que una persona atienda desde el primer mensaje**, así que lo que optimizan es escribir rápido (citar, macros, atajos). Aquí la IA atiende primero y la persona entra en el relevo: recibe un caso, entiende qué hizo la IA, actúa, y lo devuelve o lo cierra. Las etapas que no existen en un inbox genérico —devolver a la IA, intervenir sin escalada, aprobar lo que la IA propone— no estaban en la lista, y "citar un mensaje" figuraba como lo siguiente mientras el relevo estaba roto.
2. **Frenaba funciones con datos de Rapilink** (cuántos operadores tiene, ~5 conversaciones por día). Eso varía por empresa —una trabaja con 1 operador, otra con 10— y la bandeja es la misma para todas. Es el mismo error que la regla multi-tenant prohíbe para la configuración, aplicado a la priorización.

**Fuente de verdad del diseño: [SPEC/CONTRATO_RELEVO_IA_HUMANO.md](SPEC/CONTRATO_RELEVO_IA_HUMANO.md).** Esta sección resume el porqué y el orden; el modelo de estados, las transiciones, las invariantes, los 16 defectos con su evidencia y los tests viven en el contrato. Si difieren, manda el contrato.

**Cómo se llegó.** Dos revisiones independientes del código coincidieron en el hueco principal (no se puede devolver a la IA desde la bandeja). Después, una auditoría externa (sin acceso al repo) marcó que D1–D7 no eran siete problemas sino síntomas de una carencia: **no existía un modelo explícito del relevo IA ↔ humano**, solo cinco booleanos con combinaciones ambiguas. El contrato se escribió sobre un mapeo del código en `92ebe78` y pasó una ronda de auditoría (arquitectura base aprobada; 14 correcciones incorporadas en la versión 2).

**Qué define el contrato, en una línea cada cosa:**
- **Control** (`ia`/`humano`) y **asignación** se guardan en base; la memoria del proceso nunca decide la pausa.
- **A quién le toca actuar** se calcula con reglas en orden sobre hechos guardados (control, asignación, origen de los mensajes, aprobaciones, pendiente interno), nunca se guarda.
- **Origen y autor** de cada mensaje van aparte del `rol` que usa el modelo, y el `rol` nunca se reemplaza.
- **Eventos del relevo** en una tabla donde solo se agregan filas, con esquema versionado y sin datos crudos.
- **Efectos externos** (caso CRM, ticket) en una cola con reintento: un fallo de integración no le devuelve la conversación a la IA.
- **Devolver a la IA** solo se completa cuando el mensaje que la acompaña fue aceptado por el canal.
- **Acciones aprobables** con revalidación declarada por herramienta y vigencia; si no se puede comprobar, no se ejecuta.

**Defectos encontrados (detalle y evidencia en el contrato, §13):** D1–D7 de la primera revisión, más D8 (tras un reinicio la IA toma como propio lo que escribió una persona), D9–D10 (la pausa se pone o se levanta solo en memoria), D11 (aprobar una acción: doble ejecución posible, quién aprobó sale del request, sin revalidación), D12 (notas internas en el insumo de resúmenes), D13 (el cierre por inactividad cierra conversaciones que esperan a una persona), D14–D16. **D7 estaba mal descrito en la versión anterior de esta sección:** las acciones de la IA que esperan aprobación no se aprueban en `/tickets/approvals` (ese es el cierre de casos del CRM); no aparecen en **ninguna** pantalla.

**Verificado después:** la lista de conversaciones se pide entera cada 8 s y la consulta no tiene `LIMIT` (`+layout.svelte:65-67`, `db.py:469-481`). **De otro alcance:** cada instalación del frontend atiende un solo tenant (`PRIVATE_ASISTENTE_TENANT`).

**Ya hecho:** estados de entrega + reintentar (06/09/2026); ventana de 24 h + plantillas (08/09/2026, §8.12); buscador de documentación dentro de la conversación (`/api/sugerencias`; copia, no inserta).

#### Orden de construcción (acordado en auditoría, 16/09/2026)

| # | Trabajo | Por qué en esta posición |
|---|---------|--------------------------|
| 0 | **Contrato del relevo + invariantes** | Sin modelo, cada arreglo parcha booleanos y rompe el anterior |
| 1 | **D3 falla cerrado** (UI + backend) | Hoy se contaminan historiales con mensajes que el cliente no escribió |
| 2 | **Origen y autor de mensajes + D8** | Integridad del historial que reconstruye la IA tras cada deploy |
| 3 | **D1: devolver a la IA** (en fases, con entrega aceptada) | Cierra el ciclo humano → IA |
| 4 | **D4 + D5: asignación y cola** | La cola deja de mentir |
| 5 | **Intervenir completo** | Tomar el control sin escalada |
| 6 | **D7: aprobación en contexto** + revalidación | La intervención humana propia del producto |
| 7 | **Desenlace + cierre + sincronización del ticket** | Cierre operacional verdadero y dato para aprender |
| 8 | **Paginación y búsqueda en servidor** | Deuda de escala; va después de los problemas de corrección |
| 9 | **Ficha de handoff con fuente y frescura** | Entender el caso en segundos (extiende la ficha que ya arma el código) |
| 10 | **Transcripción de audio** | ✅ Hecha: las notas de voz se transcriben antes del turno (`nucleo/canales/transcripcion.py`, `gpt-4o-transcribe`); el texto fijo `"[El cliente envio un audio]"` queda solo si la transcripción falla (verificado el 30/10/2026) |
| 11 | **Borrador asistido** | Depende de 9 |
| 12 | **Comodidades** (citar, borradores, @menciones, macros, atajos) | Las de equipos grandes, diseñadas para no estorbar a quien trabaja solo |

Fuera de la bandeja, anotadas en la auditoría como de alto valor: **correlación de averías** (varios clientes de la misma PON escalando a la vez → posible incidencia común; verificar antes qué expone SmartOLT) y **datos con frescura** en toda ficha técnica (fuente + hora de cada medición).

**Construcción en fases B1–B7** (contrato §15), cada una auditada antes de integrarse; se construye en `feature/bandeja-relevo` y **un único responsable integra y despliega** (separación de git, no de diseño: es un solo desarrollo). B1 D3 falla cerrado · B2 origen y autor de mensajes · B3 control, asignación y eventos · B4 sincronizaciones externas y reconciliador · B5 acciones y revalidación · B6 frontend del relevo y desenlaces · B7 lectores del legado y backfill.

**Gates antes de desplegar** (contrato §16): G1 el motor exige `MOTOR_SERVICE_TOKEN` (**verde en producción**) · G2 reloj activo (medido en producción: sí, ciclo ~60 min) · G3 acciones pendientes contadas · G4 evidencia del backfill · G5 casos dorados · G6 preflight de DDL y backfill (sin sesiones retenidas, volumen medido) · G7 reconciliador con cadencia propia de 1–5 min. · G8 revisión de las 16 conversaciones reales de legado · G9 recibo de entrega (**verde en producción** el 16/09/2026: `wamid` persistido y entregado correlacionado; ya no es pendiente) Restricción transversal: **ninguna transacción de base abierta mientras se espera una operación externa** (`idle_in_transaction_session_timeout = 60s` en producción).

**Cerrar con «Otro» exige una nota (10/11/2026).** El cierre manual pide en qué terminó el caso (B6) para poder contar dónde fallamos, y una captura mostró «Otro» elegido con la nota vacía y el botón habilitado: un cierre que no cuenta nada. Desde ese día el motor rechaza «Otro» sin nota en las tres puertas (cerrar, completar un desenlace después y G8), no solo la pantalla (`nucleo/relevo/desenlaces.py::validar_nota`). Un código propio de una empresa con categoría `otro` no la exige: ya tiene un nombre que dice qué pasó. En el mismo cambio el catálogo pasó a mandar el **grupo** de cada código (dónde estuvo la falla / no era una falla de la red), y la pantalla los muestra separados; los nombres de la base llevan tilde. Lo que se guarda y se cuenta es el código, así que ninguna fila ni métrica cambió.

**La pestaña Cliente muestra lo que el cliente debe, no el «saldo» de la ficha (10/11/2026).** La sección Facturación mostraba el `saldo` de la ficha del ISP, el mismo número que el 07/11 dio 0,00 para un cliente con una factura pendiente y el servicio suspendido, y que el agente de cobro dejó de usar ese día. Quien atendía podía leer «al día» donde había deuda. Desde este cambio la Bandeja pide `GET /conversaciones/<id>/cuenta`, que corre **el mismo cálculo que el agente** (`nucleo/herramientas/cuenta.py::estado_de_cuenta`, con la herramienta que la empresa marca `calcula_estado_de_cuenta`): el cliente sale de la identidad de la conversación, la suma la hace el código, y si el proveedor devuelve facturas de otro no hay cifra. La pantalla muestra cuánto debe, cuántas facturas pendientes y vencidas, la más antigua y el link de pago para copiar; «no se pudo calcular» se dibuja distinto de «al día» y lo dice. Una empresa sin esa herramienta no ve ninguna alarma: sólo lo que trae su ficha.

**Dos decisiones de la auditoría que no hay que redescubrir:** (1) si el evaluador decidió que hace falta una persona, un fallo del CRM o de WispHub **no** le devuelve la conversación a la IA; (2) la medición de razonamiento ON/OFF **nunca** justifica quitar una aprobación humana: la config nueva de revalidación se activa cuando la medición cierre.

#### Reglas que gobiernan este orden

- **Ninguna métrica de una empresa decide si algo se construye.** Puede ordenar prioridades; no puede descartar una función que otra empresa necesita.
- **Las macros siguen bloqueadas por método, no por tamaño:** se guardan en `tenant_config`, y cada guardado parte la medición de razonamiento ON vs OFF en un grupo nuevo. Se destraban cuando termine esa medición.

#### Descartado, con motivo

- **Traducir mensajes:** los clientes de un ISP local escriben en el idioma del ISP. Reabrir si entra una empresa con clientela multilingüe.
- **Llamadas desde la bandeja, enlace directo a un mensaje, galería de adjuntos:** no resuelven ninguna etapa del relevo.
- **Mensajes interactivos de WhatsApp (botones, listas):** no son de la bandeja; son del roadmap del asistente.

---

### 8.12 La ventana de 24 h de WhatsApp, visible antes de escribir (08/09/2026)

Meta solo acepta texto libre dentro de las 24 h desde el **último mensaje del cliente**; fuera de eso solo pasan plantillas aprobadas. El motor ya sabía enviarlas y ya manejaba el rechazo `131047` — pero eso aparecía **después** de escribir la respuesta.

**El punto delicado es de dónde sale la fecha.** `conversations` tiene `actualizado_en` y `ultimo_mensaje_en` a mano, y las dos son la respuesta equivocada: se mueven cuando escribimos nosotros, así que la pantalla diría "quedan 23 h 58 min" y el envío fallaría igual. La ventana se calcula con un subselect sobre `rol = 'user'` y nada más. Fijado en `tests/test_ventana_whatsapp.py`.

**La UI informa, el backend manda.** El cálculo local no autoriza: el manejo del rechazo de Meta sigue vivo, y el contador descuenta tiempo transcurrido en vez de recalcular desde una fecha absoluta.

**Enviar una plantilla no reabre la ventana** — se guarda con rol `assistant`, que es el rol que el cálculo ignora. No hay bandera que alguien pueda olvidar de apagar.

**Limitación real de la cuenta, que esta pantalla destapó:** Rapilink tiene **una sola plantilla aprobada** en Meta (`bienvenida`, categoría MARKETING, sin variables) y su texto dice *"Bienvenido a Isergy"*. Para retomar un caso de soporte hace falta una plantilla **UTILITY** propia, y aprobarla lleva días. **Acción operativa pendiente, independiente del desarrollo.**

---

### 8.13 DECISIÓN — una plataforma para varios ISPs, no una instalación por cliente

**Decidido el 24/09/2026.** Ante la pregunta de cómo se vende Dexter cuando
aparezca el segundo ISP, se elige **una sola plataforma donde entran varias
empresas**, y se descarta el despliegue por cliente.

Lo que se descarta y por qué: un stack completo por ISP no cuesta código —hoy
funcionaría tal cual— pero se paga en mantenimiento para siempre. Cada
actualización se repite N veces, cada cliente puede quedar en una versión
distinta, y el día que una migración falle en uno solo hay que diagnosticar un
entorno que ya no es igual a los demás.

**El motor ya está listo para esto.** La URL del webhook lleva el tenant
(`/canales/whatsapp/<slug>`), las credenciales van cifradas por empresa en
`asistente.tenant_secrets`, y el aislamiento está medido: `app_backend` sin
fijar empresa ve **0 filas**, no todas. BottleCRM ya es multi-organización.

**Lo que falta es el frontend.** Saca el tenant de una variable de entorno y
nunca de la organización de quien inició sesión. Medido el 24/09/2026:

| | |
|---|---|
| Archivos | 70 |
| Apariciones | 80 |
| De ellas, **la misma línea exacta** (`const tenant = env.PRIVATE_ASISTENTE_TENANT;`) | **73** |
| Que deriven el tenant de la sesión | **0** |
| Repartidas en | `routes/api` 46 · `routes/(app)` 13 · `lib/server` 11 |

Que 73 de 80 sean idénticas cambia el tamaño del problema: **no son 80
ediciones a medida, es un ayudante y una sustitución mecánica**, más cuatro
casos particulares. Y el ayudante tiene que ser uno solo — el esquema del
formulario de Campo ya enseñó qué pasa cuando el mismo dato se interpreta en
varios lugares.

**El problema de diseño que queda abierto, y no es menor.** El motor resuelve
`slug → organization_id` (`asistente.tenant_config`). La plataforma necesita la
**inversa**, y el frontend no puede consultarla: se conecta a través de Django,
que entra como `crm_user` y **no tiene privilegios sobre el esquema
`asistente`**. Es el mismo principio que ya gobierna el contexto técnico —
*"Django no habla con WispHub ni con SmartOLT; el motor sí"*— así que la
resolución debería pedírsela al motor, no abrir un segundo camino.

**El supuesto del que depende todo esto está comprobado** (24/09/2026, contra
el esquema): `asistente.tenant_config` tiene `organization_id` como **clave
primaria** y `slug` con **restricción UNIQUE**. Es una biyección, así que la
inversa es una función y el diseño se sostiene. Si no lo hubiera sido —una
organización con varios tenants— habría que haber replanteado todo antes de
tocar una línea.

La tabla además tiene RLS por organización (`organization_id =
asistente.org_actual()`), así que el endpoint que resuelva la inversa tiene que
fijar el contexto como cualquier otra lectura.

**Dos decisiones que van junto con esta:**

- **El dominio del webhook.** `motor.rapilinksas.co` lleva la marca del primer
  cliente. Con esta decisión tomada, conviene mudarlo a un dominio neutro
  **antes** del segundo ISP: después obliga a que *cada* cliente reconfigure su
  webhook en Meta a mano. *(Resuelto el 31/10/2026: pasa a un dominio de Dexter
  al salir a producción; ver §8.17, Ola 4.)*
- **`--workers 1`.** El historial caliente de las conversaciones vive en la RAM
  del proceso. Aguanta con hilos, pero es un techo real con varias empresas, y
  se levanta el día que ese historial viva en `asistente.conversations`.
  *(Decidido el 31/10/2026: se queda en un proceso; ver §8.17, Ola 4.)*

**Y una advertencia medida:** esta deuda **crece sola**. Cuando se anotó por
primera vez eran 23 lugares; hoy son 80. Cada pantalla nueva del asistente suma
otra aparición, así que posponer la ejecución encarece la decisión que ya se
tomó.

### 8.14 DECISIÓN — el área de un caso sale del departamento del ticket, y cada persona ve siempre lo suyo (20/10/2026)

**El error que la originó.** El usuario comparó los tickets abiertos de WispHub
en Soporte y Operativo (64) con las tarjetas de Dexter (37 + 35 = 72) y no
coincidían. Medido en producción ese día con un comando de solo lectura: **816 de
816 casos abiertos sin `Case.area` escrita**. El campo existe desde el 16/10 y el
backend lo aceptaba, pero el alta lo descartaba y la relectura de WispHub nunca
lo mandaba. Así el área de cada caso salía de la persona asignada, y las
tarjetas contaban personas, no departamentos.

**Lo que se decidió**, con el usuario:

1. El área de un caso la da la regla de importación (`importacion_tickets.destinos`,
   departamento y asunto del ticket), al crearlo **y cada vez que se relee**. Si
   el ticket cambia de departamento en WispHub, el caso cambia de área. Si la
   regla no resuelve un área declarada, no se escribe nada: no se adivina y no
   se borra.
2. **El departamento Operativo de WispHub es el área `operativo`** en Dexter.
   Hasta ese día iba a `soporte_tecnico`. Consecuencia buscada: las tarjetas de
   Tickets coinciden con los departamentos. Consecuencia aceptada: los tickets
   nuevos de Operativo se asignan a gente de operativo.
3. **Una persona siempre ve en Tickets los casos que tiene asignados**, aunque
   sean de otra área. Sin esto, escribir el área sacaba de la lista de un
   técnico los tickets que le tocan. Las tarjetas por área siguen contando por
   el área del caso, y la pantalla dice cuántos de la lista son de otra área.

**Lo que la reabre:** que una persona necesite ver un área entera que no es la
suya (eso es un rol, no esta regla), o que un departamento de WispHub deje de
corresponder a un área de Dexter. Lo primero se resuelve con permisos; lo
segundo, en `destinos`, que es configuración del tenant.

### 8.15 DECISIÓN — Dexter se concilia con WispHub cada hora, sin trabajo manual (20/10/2026)

**El error que la originó.** Con las áreas ya completas, el usuario volvió a
comparar y sobraban 7 tickets en Dexter: los había cerrado en WispHub esa
tarde, y Dexter relee 200 casos por hora, así que tardaba hasta ~4 h en
enterarse. Además, dos tickets borrados en WispHub (404) dejaban su caso
abierto para siempre, y una relectura en paralelo devolvió 80 de 808 con
`429` que quedaban escritos como error. Pidió que se mantenga sincronizado
«bajo cualquier pronóstico de error, que no se tenga que repetir ni cerrar
manual».

**Lo que se decidió:**

1. Cada vuelta del reloj pide a WispHub la **lista entera de abiertos** de los
   últimos `conciliar_meses` (configuración del tenant; 24 en Rapilink), en
   tramos de 59 días: sin fechas WispHub solo devuelve el último mes.
2. La reconciliación relee **primero** los casos abiertos en Dexter que ya no
   están en esa lista. Un cierre en WispHub se ve en la vuelta siguiente.
3. Un `429`, un 5xx o una caída de red **no se escriben**: el caso queda para
   la vuelta siguiente.
4. Un ticket que da 404 dos veces, separadas por una hora, queda «Eliminado» y
   el Supervisor lo cierra por el mismo camino y con las mismas compuertas que
   un «Cerrado». **Nunca en masa:** solo si esa vuelta consiguió la lista
   entera y el ticket no está en ella, y nunca más de 10 por vuelta; si son
   más, no se declara ninguno y queda una alarma en el log. Una credencial
   rota da 404 a todo, y eso no puede cerrar casos.

**Lo que la reabre:** que WispHub exponga un filtro por fecha de cierre o de
modificación (sería una sola consulta en lugar de los tramos), o que el tope
de 10 eliminados por vuelta se quede corto con borrados reales.

### 8.16 DECISIÓN — La bandeja como WhatsApp: un chat por número (21/10/2026)

**El error que la originó.** Reportado por el usuario: *"cuando uno escribe
desde el mismo numero de telefono se crea una nueva conversacion como si fuera
otro numero nuevo"*. Medido en el código ese día: no era una carrera ni un
formato de número distinto. `registrar_mensaje` reutiliza solo una conversación
`abierta`, y cuatro caminos la cierran (la IA cuando el cliente confirma, el
plazo, el operador y las 24 h de inactividad). Lo siguiente que escribe ese
número abre otra conversación, y la bandeja —que listaba conversaciones— la
mostraba como una ventana nueva. Era la conducta del contrato del relevo.

**Lo que se decidió**, con las palabras del usuario: *"el sistema puede cerrar
la conversacion pero debe mostrar los mensajes anteriores como whatsapp"*; y
que el equipo **pueda escribirle** a un número aunque su última conversación
esté cerrada.

1. Por dentro nada cambia: cerrar sigue siendo cerrar, y el desenlace, las
   métricas, el Supervisor y el resumen que recibe la IA son por conversación.
2. La bandeja muestra un **chat** por número `(canal, usuario_externo)`, con
   las conversaciones anteriores arriba y una marca de cierre entre ellas que
   dice solo lo que quedó registrado. Lo calcula el motor
   (`GET /conversaciones?por_numero=1`, `GET /conversaciones/<id>/hilo`).
3. Si un número tiene dos conversaciones abiertas, ninguna queda escondida: la
   fila lleva el estado de la más urgente y la ventana avisa de la otra con un
   enlace para atenderla.
4. Escribirle a un chat cerrado **no reabre** la conversación: abre una nueva
   del mismo número, en manos de quien escribe (T21). Fuera de las 24 h, solo
   plantilla; a un número dado de baja, nada. Desde la pantalla del ticket,
   igual: si el número ya tiene una abierta se escribe ahí, y la copia va al
   ticket del caso. En el simulador no corre.
5. Lo que encontró el diseño en el camino: el motor **aceptaba** texto, media y
   plantilla en una conversación cerrada; solo la pantalla lo impedía. Ahora el
   motor lo rechaza (contrato X26).

Contrato del relevo v3.2 (C19, C20). Ficha:
`SPEC/objetivos/bandeja-como-whatsapp.md`.

**Lo que la reabre:** que una empresa necesite ver cada conversación por
separado en la cola (sería un ajuste de la bandeja, no un cambio del relevo), o
que T18 empiece a registrar quién cerró y cuándo — entonces la marca de cierre
lo diría sin cambiar nada más.

### 8.17 DECISIÓN — la reestructura por la tesis de capacidad (30/10/2026)

**El error que la originó.** El usuario preguntó si el proyecto iba por buen camino para su negocio —venderles a los ISPs que con menos personal rinden más— y delegó en esta sesión decidir qué reestructurar. La revisión encontró que **el PRD no decía cuál era el negocio** (su §1 describía un asistente interno con un modelo local; sus métricas eran "tiempo de consulta" y "adopción") y que su principio **congelaba la autonomía** justo donde vive el ahorro. Se revisó el código en cinco frentes en paralelo (medición, autonomía, alta de un ISP, proactividad, escala) y se verificó a mano lo que decide.

**Lo medido ese día** (VERIFICADO salvo donde dice otra cosa):

| Hallazgo | Evidencia |
|---|---|
| La única cifra de resultado en una pantalla es la tasa de escalada, y no filtra por canal: mezcla pruebas con clientes | `persistencia.tasa_escalamiento` (`db.py`), `/agentes`; `canales.REALES` no se aplica |
| Lo resuelto sin persona, el recontacto, las visitas evitadas y las aprobaciones **se pueden calcular con datos que ya se guardan**; nadie los junta | `conversations.control`/`cerrada_por_tipo`, `relevo_eventos`, `messages.origen` (desde 16/09), `verificaciones_accion`, `acciones_propuestas.estado` |
| `reiniciar_ont` exige aprobación humana en **cada** caso | `irreversible: true`, `aprobacion_humana: true` en `tenants/rapilink.config.yaml` (M06-A, 21/09) |
| Ninguna herramienta declara `nivel_autonomia`; nada conecta la tasa de aprobación con el nivel | `techo.py`; `indicadores.py` calcula `tasa_aceptacion` sin consumidor |
| Dexter casi no le escribe primero a ningún cliente: hay un **catálogo de 11 avisos** configurables con su plantilla e interruptor, pero **solo la encuesta tiene disparador** | `nucleo/config/mensajes_catalogo.py::EVENTOS`; `mensajes_automaticos.enviar` solo lo llama `encuesta.py`; `POST /avisos/whatsapp/<tenant>` sin llamador fuera de tests |
| La falla de barrio se diagnostica como una casa: 0/10 | Con la ONU en línea, el prompt reinicia sin consultar `consultar_incidente_red` (`SPEC/DEXTER_ESTADO_ACTUAL.md`, validación de producción) |
| El frontend ya es multi-empresa; **el backend Django no**: 9 lecturas de `MOTOR_TENANT` con respaldo `or "rapilink"` (fallan ABIERTO) y un correo de Rapilink fijo | `solicitudes/entrega.py:120,215,291` · `gestion.py:65` · `views.py:140` · `campo/services/despacho.py:453,510` · `telemetria.py:47` · `operaciones/cierre_de_caso.py:254` · `entrega.py:32` |
| El reloj descubre las empresas leyendo `tenants/*.config.yaml`: dar de alta una exige commit y deploy | `nucleo/reloj.py` |
| La config de Rapilink tiene 7.299 líneas; ~60-70 % es contenido propio de la empresa (prompts, escalamiento, catálogos) | INFERIDO por secciones; los conectores compartidos ya existen (`conectores/wisphub.yaml`, `smartolt.yaml`) |
| Un solo proceso con el historial en memoria; un solo proveedor de modelo sin respaldo | `--workers 1 --threads 8` (`docker-compose.prod.yml`), `api.py::_sesiones`; `cliente.py::chat()` |
| La transcripción de voz manda el audio del cliente a OpenAI y no había registro de que la autorización de tratamiento lo cubriera | `nucleo/canales/transcripcion.py` (30/09/2026). **Resuelto por el usuario el 30/10/2026** (RNF-01) |

**Lo que se decidió**, en el orden en que se construye. Cada ola se mide con la métrica de §2 antes de pasar a la siguiente.

**Ola 1 — medir, y cerrar lo que falla abierto**

1. **Tablero de capacidad.** Las métricas de §2, por empresa, calculadas en el motor (`db.py` → endpoint → pantalla), filtradas a `canales.REALES` y con fecha de corte desde que existe `messages.origen`. Los minutos por conversación y por visita son configuración de cada empresa (`TenantConfig.capacidad`). La tasa de escalada actual se corrige para que filtre por canal. Contrato: `SPEC/objetivos/tablero-de-capacidad.md`. *Va primero porque sin él ninguna de las demás olas puede probar que acerca la tesis, y la Ola 3 lo necesita como insumo.*
2. **La falla de barrio se consulta antes de tocar una casa.** `reiniciar_ont` agrega `consultar_incidente_red` a sus `exige_previas`, con la condición de que no haya caída compartida: la garantía queda en código y no depende del orden del prompt (§7.4). El prompt se alinea después. Se mide con `cli/bateria_flujos.py` (hoy 0/10). *En una caída general es cuando más personas hacen falta: es el peor momento para que la IA mande a reiniciar treinta casas.*
3. **El backend Django falla cerrado.** Se quitan los 9 respaldos `or "rapilink"` y el correo fijo: sin tenant no se sirve nada. Es un defecto de seguridad de la misma familia que `app_backend` sin tenant (ARQUITECTURA.md), no una mejora de multi-empresa.

**Ola 1 hecha en código el 30/10/2026 (rama `producto/tesis-de-negocio`, sin desplegar).** Lo medido:

- *Tablero*: `nucleo/persistencia/capacidad.py` (conteos en SQL) + `nucleo/observabilidad/capacidad.py` (tasas y minutos) + `GET /reportes/capacidad` + pantalla `/capacidad` (solo ADMIN). `tests/test_tablero_capacidad_base.py` contra PostgreSQL real afirma el número exacto de cada métrica, y caza tres mutaciones (sin filtro de canal real, ignorar las acciones aprobadas, la tasa de escalada vieja sin filtro). La cadena hasta la pantalla la cubre `capacidad-servidor.test.js`. Decisiones de esta sesión: "fin" de una conversación es su **último mensaje que no es una nota**, no el evento `cerrada` (los cierres de legado y T18 no lo dejan); cualquier acción propuesta cuenta como "con persona"; los minutos son **dos** parámetros (por conversación y por visita) y las personas del equipo un tercero, no "por tipo de caso", porque una conversación no tiene un tipo confiable; **Rapilink no tiene minutos declarados** y el tablero los muestra en null hasta que la empresa los dé.
- *Falla de barrio*: `reiniciar_ont` exige `consultar_incidente_red` con `es_incidente_de_red: false` (`tests/test_reinicio_no_en_caida_de_barrio.py`). El motor la vuelve a medir al aprobar. **Lo que falta medir:** la batería de flujos (`cli/bateria_flujos.py`), que pasa por el turno y necesita la red de producción; el humo de `cli/evaluar.py` dio 8/9, igual a su línea base, pero no tiene caso de reinicio. El prompt no se tocó: el motor le dice al modelo qué previa falta.
- *Backend*: los 9 respaldos y el buzón fijo, con su guarda de arquitectura (`common/tests/test_motor_tenant_falla_cerrado.py`). El buzón que recibe las solicitudes es de cada empresa: `Org.correo_solicitudes`, que el administrador carga en Ajustes → Organización (31/10/2026; primero fue una variable de entorno, y una variable es una instalación por empresa). Sin cargarlo, la solicitud queda en `fallo_integracion` y no se pierde.
- *El backend deja de ser una instalación por empresa (31/10/2026).* Fallar cerrado no alcanzaba: `MOTOR_TENANT` seguía siendo **una** variable por proceso, así que con dos empresas en la misma instalación la solicitud de la segunda creaba el ticket en el WispHub de la primera, su Supervisor razonaba con el modelo de la primera y leía sus áreas. Ahora cada pedido al motor lleva la empresa de la **organización del objeto que se trata** —la orden, la solicitud, el caso, la propuesta— y se la pregunta al motor (`operaciones/areas_del_tenant.py::tenant_de`, que reusa `/tenant-de-organizacion/<id>`, el mismo camino del frontend y de los permisos de la Bandeja desde el 24/10). Sin empresa no sale nada (`sin empresa en el motor`). Son 16 lectores en `campo/`, `operaciones/` y `solicitudes/`; la ingesta de documentos al asistente leía igual `ASISTENTE_TENANT` —un documento de una empresa terminaba en el corpus de otra— y pasó a lo mismo, y la purga de retención recorre todas las empresas. El cerebro del Supervisor recibe la empresa de `razonar(org, …)` por contexto, porque su puerta al modelo la sustituyen decenas de pruebas con la firma `(mensajes, tools)`. Guarda: `common/tests/test_motor_tenant_falla_cerrado.py` falla si algo vuelve a leer la empresa del entorno, y afirma con dos organizaciones que lo de B sale con el tenant de B aunque la variable apunte a A. `docker-compose` ya no declara ninguna variable de empresa: ni `MOTOR_TENANT`, ni `ASISTENTE_TENANT`, ni `PRIVATE_ASISTENTE_TENANT` (el frontend ya no la leía).

**Lo que cambió la auditoría del mismo día** (`revisor-de-pii`, `auditor-de-frontera`, `auditor-independiente` sobre `20687706`). Dos hallazgos inflaban el tablero **a favor de Dexter**, que es justo el número que se le muestra a quien compra:

| Hallazgo | Qué se hizo |
|---|---|
| La visita que agenda el código no pasa por `tool_calls` (queda en `conversations.ticket_operativo`), así que un reinicio seguido de visita automática contaba como visita evitada. La prueba lo escondía: fabricaba el evento en `tool_calls` | Un `ticket_operativo` del mismo cliente en la ventana también desmiente la visita evitada; la prueba siembra ese caso por la columna real |
| Ventanas incompletas contaban como resultado: un reinicio de ayer como visita evitada, una conversación cerrada hace una hora como "sin recontacto" | Solo se evalúan reinicios con sus días ya cumplidos y conversaciones con sus 72 h ya cumplidas; los que siguen en ventana se informan aparte |
| Una conversación que abre un operador (T21) contaba como recontacto | Recontacto = un mensaje **del cliente** en otra conversación |
| Una nota interna corría el fin y volvía "con persona" a la conversación | Las notas (`rol = 'nota'`) no cuentan para ninguna de las dos cosas |
| Visita automática y cierre por inactividad contaban como "resueltas sin persona" | Un ticket operativo es "con persona"; las cerradas por inactividad van aparte (`por_inactividad`), porque un cliente que dejó de contestar no confirma que esté resuelto |
| El divisor de la métrica norte eran los operadores que tocaron la bandeja | Pasa a `capacidad.personas_del_equipo`, declarado por la empresa como los minutos; lo medido queda como dato informativo |
| La guarda M06-A del reinicio quedó con 6 fallos nuevos (el doble de prueba no preparaba la previa nueva) | Corregido: vuelve a sus 2 fallos preexistentes. **Error de método propio**: comparé las suites por archivo y M06-A ya estaba en rojo, así que el aumento no se vio. Desde acá se comparan por comprobación |
| Lo nuevo de la config solo vivía en el YAML, y el YAML de Rapilink no se puede cargar entero (pisaría la encuesta en modo prueba) | `cli/cargar_claves.py`: sube **solo** las claves nombradas, por el mismo camino validado del editor. Y los tres números que declara la empresa se editan desde `/capacidad` (§3.3), `PUT /configuracion/capacidad` |
| Un cierre de caso sin empresa quedaba rotulado "el motor no respondió" | Motivo propio, `SIN_EMPRESA_EN_EL_MOTOR` (se llamó `FALTA_MOTOR_TENANT` hasta que la empresa dejó de ser una variable): se sabe que no salió nada |

**Límites que quedan escritos, no resueltos:**

- *"No sé" pasa como "no hay caída".* `consultar_incidente_red` devuelve `es_incidente_de_red: false` también cuando no pudo ubicar la ONU, en los primeros minutos de una caída (SmartOLT agrupa con 2–5 min de demora) y ante un cuerpo inesperado. La previa acota y no autoriza —siguen la señal, el ping y la aprobación humana—, así que lo peor es un reinicio inútil. Cerrarlo exige que la herramienta distinga "sin dato" de `false`, y eso cambia lo que ve el modelo: queda para cuando se mida.
- *Una visita cargada a mano en el sistema del ISP no se ve* desde Dexter: la visita evitada sigue siendo una estimación, y la pantalla lo dice.
- *Lo que todavía es de una instalación* (31/10/2026): el backend y el frontend ya sacan la empresa de la organización; el reloj, desde el mismo día, la descubre en la base, y el dominio del webhook pasó a ser un dato de la instalación (Ola 4, abajo). Lo que queda es el paquete base de agentes.
- *La empresa de cada organización la resuelve el motor por HTTP*, con 15 minutos de caché (60 s si no contestó). Con el motor caído no sale nada, que ya pasaba: todos esos pedidos iban al motor de todos modos.

**Para desplegar, en este orden** (lo decide una persona; push = deploy):

1. Push, y que el motor y el backend levanten (el backend aplica la migración `common/0046`). **Comprobar en seguida que la organización de Rapilink tiene empresa en el motor**, porque desde el 31/10 sin eso no sale nada del backend —ni tickets de solicitudes, ni ping, ni cierres, ni el Supervisor—: `docker exec <backend> python manage.py shell -c "from common.models import Org; from operaciones.areas_del_tenant import tenant_de; print([(o.name, tenant_de(o)) for o in Org.objects.filter(is_active=True)])"` tiene que mostrar `rapilink` al lado de Rapilink. Es el mismo camino que ya usa el frontend en producción, así que se espera que esté; si no está, revertir el deploy antes de seguir.
2. El administrador de Rapilink carga en Ajustes → Organización el correo que recibe las solicitudes (hasta hoy `info.rapilinksas@gmail.com`, fijo en el código). Hasta que lo cargue, las solicitudes nuevas quedan en `fallo_integracion`.
3. `py -3.13 cli/cargar_claves.py tenants/rapilink.config.yaml --clave capacidad --clave "herramientas[reiniciar_ont].exige_previas" --clave "herramientas[reiniciar_ont].descripcion"`: primero sin `--aplicar`, mirar, y después con `--aplicar`.
4. `py -3.13 cli/diferencias_config.py rapilink` y `py -3.13 cli/evaluar.py rapilink --humo --base` (CLAUDE.md §6).
5. Que la empresa declare en `/capacidad` sus minutos y sus personas.
6. **El reloj ve a Rapilink en la base** (desde el 31/10 no mira la carpeta `tenants/`): dentro de `motor-reloj`, `RELOJ_HABILITADO=1 python -m nucleo.reloj --once --dry-run`, y la línea `ciclo inicio` tiene que nombrar a `rapilink`. Si sale vacía con la base arriba, el usuario del reloj no puede leer `tenant_config.activo`: el reloj no hace nada (falla cerrado) hasta que se le dé.
7. Opcional, cuando exista el dominio de Dexter: `WEBHOOK_BASE_URL` en Dokploy (DESPLIEGUE.md §4.d).

**Ola 2 — que la IA inicie, no solo responda**

4. **Avisos proactivos por WhatsApp.** El catálogo, las plantillas y los interruptores ya existen (28/10/2026): lo que falta es **conectar el disparador** de cada aviso a su evento, y sumar dos eventos al catálogo. En este orden: (a) **caída masiva** a los clientes del PON afectado —evento nuevo; la detección ya existe en `operaciones/deteccion.py` y `correlacion.py`—; (b) **ticket cerrado** como seguimiento ("¿quedó funcionando?"), que además alimenta el recontacto; (c) **visita confirmada** —evento nuevo— y **ticket creado**; (d) **recordatorio de pago** y **suspensión**, que son de disparo diario contra WispHub. Todo respeta la baja (Ley 1581) y el modo prueba por números que ya tiene el catálogo. *Un aviso de caída evita cientos de mensajes entrantes; es la reducción de volumen más grande disponible.* **Bloqueo operativo:** plantillas UTILITY aprobadas por Meta para cada empresa (se crean desde Dexter desde octubre; la aprobación la da Meta y tarda días).

   **Avance del 30/10/2026 (sin desplegar)** — ficha `SPEC/objetivos/avisos-proactivos.md`:
   - *La puerta común*: `POST /avisos/evento` → `nucleo/seguimiento/avisos.py`. Decide **cuándo** (`horario_avisos`, 7 a 20 h por defecto: el día se publica de madrugada y un WhatsApp a las 3 a. m. espera a la mañana; contesta `todavia_no` con los segundos y el CRM reagenda), **a quién** (el chat del caso si es de canal real; si no, el teléfono del ISP normalizado con `autenticacion.indicativo_pais`, sin default) y **si sale** (`mensajes_automaticos.enviar`: interruptor, prueba, baja, plantilla, una vez por clave). El número sale en la forma de `usuario_externo`, que es lo que compara la baja: un `+57 300…` la saltaría.
   - *Visita programada*: evento nuevo `visita_programada`. Al publicar el día (Supervisor o madrugada), el CRM pide un aviso por orden con clave `visita:<orden>:<fecha>` —reprogramar a otro día avisa de nuevo, republicar el mismo no—, con la franja prometida en la hora de la empresa. Pruebas: `test_destino_de_aviso.py`, `test_avisos_proactivos.py`, `test_avisos_endpoint.py` (motor) y `campo/tests/test_aviso_de_visita.py` (CRM).
   - *Auditoría del mismo día* (`auditor-de-frontera`, `revisor-de-pii`), resuelta antes del commit: un identificador de WhatsApp sin teléfono (BSUID) se convertía en un número inventado al quitarle las letras y salteaba la baja —ahora no se usa como número y, si pidió la baja, no se le escribe tampoco al móvil del ISP—; el aviso salía con la empresa de la variable de entorno —ahora la de la organización de la orden, `tenant_de_organizacion`, sin default—; una visita cancelada, movida o vencida entre la publicación y el envío se avisaba igual —la tarea repite las reglas de `publicar`—; la ruta aceptaba cualquier aviso de cliente con contexto libre —ahora una lista cerrada, `PROACTIVOS`—; y la dirección viajaba sin que la plantilla la usara —ya no—. **Queda escrito, no resuelto**: con varios móviles en el ISP y ninguno conocido, el aviso va al primero, que puede ser de un familiar (el mismo riesgo que ya acepta la verificación de identidad); medirlo en datos reales antes de encender el aviso.
   - *Ticket creado* (`ticket_creado_cliente`): cuando una persona abre un ticket desde "Nuevo ticket", el cliente no está en el chat y vuelve a escribir para preguntar si quedó registrado. Lo pide el CRM al **atar el caso a su ticket del ISP** (`/importacion/casos/{id}/vincular/`, después del commit): es la única vía por la que nace un ticket desde Dexter, así que los importados de WispHub quedan afuera solos. **El CRM manda solo el número de ticket; el motor confirma el hecho contra el ISP** (`avisos.hecho_del_ticket`): lee el ticket (`importacion_io.ticket_para_aviso`, que exige que el ISP devuelva ESE ticket) y de ahí salen el servicio, el asunto y la clave `ticket:<proveedor>:<número>`, que arma el motor. Con el servicio, el motor lee nombre y móvil de la ficha (`contacto_del_servicio`, solo con una herramienta de lectura y solo si la fila es la del servicio pedido) — en memoria, solo si le falta el destino o el nombre, y después del horario. El asunto viaja **solo si es del catálogo del ISP**: en WispHub es texto libre y 126 de 3.418 tickets traen ahí nombre y barrio de un prospecto. Un ticket sobre el cliente ficticio de instalaciones no se avisa (`servicio_sin_titular`): su ficha tiene un teléfono que no es el del prospecto. Si el ISP no contesta, `isp_no_contesta` con `reintentar_en`, y el CRM reagenda igual que fuera de horario (ayudante común `common/avisos_al_cliente.py`). Un caso terminado (cerrado, rechazado, duplicado) no se avisa: al cerrar sale la encuesta. **Cada aviso proactivo tiene un contrato** (`mensajes_catalogo.PROACTIVOS`): qué datos del contexto acepta de quien pide —nunca `empresa` ni `fecha`— y de dónde sale el destino. *Por qué así (auditorías de frontera y PII del mismo día)*: en la primera versión el motor le creía al CRM servicio, asunto y clave; con el token de servicio se podía recorrer el padrón entero y mandarle cualquier texto a cualquier cliente con una plantilla aprobada de la empresa, y el asunto se releía al enviar —editable con texto libre durante la noche que el aviso esperaba—. Pruebas: `test_avisos_proactivos.py` y `test_avisos_endpoint.py` (motor, 14 mutaciones cazadas), `cases/tests/test_aviso_ticket_creado.py` (CRM). **Por verificar antes de encender** (`verificador-de-api`): que el detalle `GET /api/tickets/{id}/` traiga `servicio.id_servicio` como el listado — si no lo trae, el aviso no sale (falla cerrado, no a otra persona). **Anotado, no resuelto**: la ruta `/avisos/evento` queda abierta si `MOTOR_SERVICE_TOKEN` no está cargado (es la regla de todas las rutas internas del motor), y un aviso con `telefono` (la visita) sigue aceptando claves distintas de quien tiene el token.
   - *Caída masiva* (`caida_masiva`, 31/10/2026): pestaña nueva **Supervisor NOC → Fallas de red** — hasta hoy ninguna pantalla mostraba las situaciones de red; solo el Supervisor las veía por chat. Lista las caídas de PON vivas y, por cada una, dos pasos: **«Preparar el aviso»** muestra a cuántos clientes y quiénes quedan afuera (equipos sin cliente, clientes no activos) y si el aviso puede salir (apagado, plantilla sin aprobar, modo prueba); **«Avisar a N clientes»** lo aprueba una persona —queda escrito quién y cuándo en `AvisoDeCaida` y en la línea de tiempo de la situación, una sola vez por situación— y sale por tandas (`aviso_de_caida.lote`, 25 por defecto, un minuto entre tandas). **A quién** lo calcula el motor (`nucleo/seguimiento/aviso_de_caida.py`): las ONU del puerto en LOS desde SmartOLT pidiendo solo serial, estado y hora (`fields=`, verificado el 19/10/2026: ningún dato de cliente viaja); de esas, **solo el grupo que se cayó junto** —un puerto acumula equipos muertos hace meses, 10 de 17 el 21/08/2026, y decirle a un ex cliente «estamos arreglando su servicio» es mentirle—, con la misma ventana de 20 minutos que `incidentes.py`; serial → servicio por el padrón del ISP (que ahora guarda el serial, en sus dos formas, sin exponerlo en ninguna búsqueda); y solo clientes en un estado que la empresa declara (`aviso_de_caida.estados_que_se_avisan`, sin default: sin declaración no se arma nada). **Qué caídas**: solo alertas de fibra (`los`, `partial_los`); un corte de energía no es una falla del ISP. **La lista no se le cree al CRM**: en cada tanda el motor vuelve a leer quiénes siguen en la falla y descarta al resto —quien recuperó el servicio entre la aprobación y su tanda no recibe un aviso viejo—; si la situación se resuelve, el envío se **detiene**. **La clave la arma el motor con lo que midió**: `caida:<servicio>:<hora en que cayó SU equipo>` — estable mientras ese cliente sigue caído (aprobar dos situaciones de la misma falla, o reintentar una tanda, no avisa dos veces) y nueva solo si su equipo volvió y se cayó otra vez. *Lo que cambió la auditoría de frontera y PII del 31/10/2026* (sin hallazgos altos; 5 medios y 7 bajos, todos resueltos salvo los anotados): la clave dependía de la `situacion` del pedido y se podía repetir; el grupo elegido era el **más grande** y un corte viejo con más equipos muertos le ganaba a la falla de hoy —ahora es **el más reciente** que junta el mínimo—; el envío podía quedar «en curso» para siempre si la cola perdía una vuelta —ahora cada vuelta lleva una **ficha de turno** (una copia reentregada por Redis no hace nada), las esperas largas se parten por debajo del `visibility_timeout`, y una tarea periódica retoma lo perdido cada 10 minutos—; un corte breve del motor detenía el envío —ahora se reintenta—; un aviso apagado a mitad seguía leyendo fichas —ahora 409 y se detiene, con el motivo en pantalla—; Meta caído hacía perder el aviso a ese cliente —ahora queda pendiente—; quedan fuera el cliente ficticio de instalaciones y un serial que el padrón tiene en dos fichas. **Anotado, no resuelto**: el padrón puede tener hasta `padron_vigencia_horas` (una ONU reasignada en esas horas cae en la ficha vieja); y las plantillas de Meta se leen una vez por cliente dentro de cada tanda. Si el aviso está apagado o sin plantilla aprobada, se dice en la vista previa y la aprobación se niega (`mensajes_automaticos.listo`), en vez de consumir la aprobación con «apagado» cliente por cliente. Pruebas: `test_aviso_de_caida.py` y `test_aviso_de_caida_rutas.py` (motor, 12 mutaciones cazadas), `operaciones/tests/test_aviso_de_caida.py` (CRM, 18), `fallas.test.js` y `fallas/page-server.test.js` (pantalla). **Antes de encender**: crear y aprobar en Meta la plantilla `falla_en_la_red` (sugerida en el catálogo), cargar `aviso_de_caida` a la base y probar en modo prueba con un número propio.
   - *«Ya quedó restablecido»* (`caida_restablecida`, 31/10/2026): cierra el aviso de caída. Cuando la situación deja de estar activa, el mismo envío pasa a una segunda fase y le pide al motor por los aprobados; el motor manda **solo a quien recibió de verdad el aviso de la falla** (lo lee de sus propias reservas, `mensajes_automaticos.caidas_avisadas`, no de una lista que le manden) **y cuyo equipo ya no está en LOS ahora** (se mide, no se supone porque la situación se cerró). Los que siguen caídos se vuelven a mirar cada 30 minutos, hasta 6 horas; si la falla vuelve antes, se detiene sin decirle a nadie que volvió. Clave `restablecida:<servicio>:<hora de la caída>`: una vuelta por falla. La persona lo ve dicho en la vista previa al aprobar la caída. Pruebas: `test_aviso_de_caida.py`, `test_aviso_de_caida_rutas.py`, `test_aviso_de_caida_base.py` (Postgres) y `operaciones/tests/test_aviso_de_caida.py` (sección G).
   - *Lo que falta de la Ola 2*: confirmación de pago, promesa, recordatorio de pago y suspensión. Necesitan leer la factura en WispHub para saber de quién es (`registrar_pago` lo pide un colaborador, no el cliente), y ese lector no está verificado en vivo: va con `verificador-de-api` antes de construirlo. La asignación a mano desde Despacho también avisa desde el 31/10/2026 (a una cuadrilla con la fecha de la jornada; a un técnico, solo si la orden tiene fecha programada).


**Ola 3 — la autonomía ganada (§2)**

5. **El mecanismo de las cuatro condiciones**, genérico en el núcleo: el código calcula por empresa y por acción si es elegible (evidencia de `acciones_propuestas` + `verificaciones_accion`), lo muestra, una persona lo promueve, y el código lo degrada solo. **Primera candidata: `reiniciar_ont`**, que ya cumple 1 y 2 (`last_status_change`, `exige_previas`). *Esto no revierte M06-A: M06-A sigue vigente para cada acción hasta que su evidencia la promueva. Es la medición nueva que exige CLAUDE.md §10 para mover una decisión cerrada.*

   **Avance del 31/10/2026 (sin desplegar)** — ficha `SPEC/objetivos/autonomia-ganada.md`. *Fase A, solo medición*: `nucleo/seguridad/autonomia_ganada.py` decide por empresa y acción si es **candidata** (1 y 2, mirando su config: `verificacion` con comprobaciones y `exige_previas` — sin nombres; con la config de Rapilink, de las 15 que piden aprobación, solo `reiniciar_ont`) y si es **elegible** (3: en la ventana de la empresa, un mínimo de propuestas revisadas por una persona, una tasa de aprobación sin cambios, **cero** verificaciones no confirmadas y **cero** ejecuciones fallidas o inciertas). Los umbrales son configuración (`autonomia_ganada.acciones`), con un **piso del núcleo** que el schema exige y que una config vieja no puede bajar: 20 revisadas, 14 días, 90 %. Revisada es lo que una persona decidió; vencida y cancelada no cuentan. La ventana se mide por cuándo se decidió. Se muestra en `/capacidad` → «Autonomía ganada», con lo que le falta a cada acción. **No cambia nada de lo que se ejecuta**: ejecutar por `frontera.critica()` (C) y degradar sola (D) son las fases siguientes, y pasan por `auditor-de-frontera`. *Fase B, promover* (mismo día): una persona ADMIN, desde `/capacidad`, con una casilla de confirmación obligatoria, le da autonomía a una acción elegible; el motor **vuelve a medir la evidencia en ese momento** y no promueve si no alcanza. Vive en `asistente.autonomia_ganada` (migración `202610310200`), fuera de `tenant_config` y con el criterio del interruptor: solo agregar, la escribe `autonomia_operador`, el runtime solo lee y puede **degradar** por una función cuyo estado está fijo en el cuerpo; sin fila, sin tabla o sin base, ninguna acción es autónoma. Retirarla siempre se puede, con motivo. *Fases C y D, ejecutar y degradar* (mismo día): una propuesta irreversible de una herramienta con autonomía vigente se ejecuta **por la misma cadena que una aprobación humana** (reserva con sello, revalidación, `frontera.critica` con interruptor y techo, idempotencia, confirmación, verificación pendiente), firmada `autonomia_ganada:<promoción>`. La aprobación vinculante acepta esa firma solo si **en el instante de ejecutar** la promoción vigente es exactamente esa, y se vuelve a leer en el último metro, justo antes del efecto. Ninguna persona puede firmar con ese prefijo. Corre en un hilo **unos segundos después de contestar** —el cliente lee «quedó pedido» antes de que se le reinicie el equipo—, solo en canales reales, nunca si el turno escaló o cerró, y solo si el turno sigue al mando (D25). Si una guarda de la frontera la frena, **vuelve a la cola de una persona** y no degrada. **Se degrada sola** (condición 4) cuando una ejecución falla o queda incierta, se relee y el efecto no está, una verificación no confirma o no se puede verificar, T20 deja una ejecución huérfana, no se pudo anotar la verificación, o hay **3 verificaciones sin resolver** con más de una hora (una verificación se resuelve cuando el cliente vuelve a escribir: un reinicio que nadie mide no es evidencia). **Topes en la base**: 10 ejecuciones autónomas por hora por empresa y una por equipo por día; pasado el tope, queda para una persona. *Lo que cambió la auditoría de frontera del 31/10* (sin caminos para ejecutar sin promoción vigente; 2 altos, 5 medios, 3 bajos, resueltos): la evidencia contaba los reinicios de la Bandeja (100 % aprobados por construcción), el simulador y las ejecuciones de la propia autonomía —ahora no—; la elegibilidad pide además **verificaciones confirmadas** (mínimo y tasa, con piso: 10 y 90 %; una no verificable cuenta en contra); promover exige ADMIN también del lado del motor y rechaza una segunda promoción activa; solo las irreversibles se pueden promover. **Anotado, no resuelto**: el recontacto por acción (la otra mitad de la condición 4) no se mide todavía; las verificaciones pendientes no se resuelven desde el reloj, solo frenan; y si una acción autónoma vuelve a la cola, el cliente no recibe un aviso aparte (la ve una persona). *Lo que cambió la auditoría independiente del 31/10* (2 altos, 4 medios, 7 bajos): **promover no habría funcionado en producción** —el motor corre como `motor_user`, que no puede asumir `autonomia_operador`, y la prueba pasaba porque corría como superusuario—; ahora promover y retirar son funciones de la base (`SECURITY DEFINER`, estado fijo en el cuerpo, solo la empresa de la sesión, una sola promoción activa, autoverificadas), y la prueba las ejecuta con el rol del runtime. **Decisión a revisar, escrita con su costo**: con eso el proceso del motor puede pedir una promoción a la base; lo que la acota es la ruta (ADMIN y evidencia medida en el momento) y, sobre todo, que el **interruptor y el techo** siguen siendo palancas solo de operador y `frontera.critica` los exige antes de cada ejecución autónoma. Si se prefiere promover solo por línea de comandos, alcanza con revocar `execute` de `autonomia_ganada_promover` a `app_backend`. Además: una autonomía que falló sola **no vuelve a ser elegible** hasta que la ventana deje atrás esa degradación (antes lo autónomo no contaba ni en contra); la evidencia exige que al menos el **80 % de los efectos se haya podido medir** (si el cliente no vuelve a escribir, la verificación queda pendiente y la tasa de confirmación no dice nada); y las verificaciones sin resolver se cuentan **desde la promoción**, no todo el historial (antes la autonomía se degradaba en su primer intento por pendientes de la época humana).

**Ola 4 — vender a la segunda empresa sin una sesión de código**

6. **Alta en un día para un ISP con WispHub + SmartOLT.** La config se parte en tres capas: conectores compartidos (ya existen), un **paquete base de agentes** con prompts genéricos parametrizados por variables de la empresa (el mecanismo `{CLAVE}` de §8.8 ya existe), y lo propio de cada empresa. El reloj descubre las empresas desde la base, no desde archivos. El webhook pasa a un dominio neutro (§8.13). **No se construye una abstracción de "proveedor ISP"** hasta que exista un cliente que no use WispHub: diseñarla con un solo proveedor a la vista produce la abstracción equivocada. Mientras tanto, ningún código nuevo fuera de `conectores/` asume un campo de WispHub que no venga ya asumido.
7. **El techo de escala.** El historial caliente pasa a `asistente.conversations` para poder correr más de un proceso (D4). Un segundo proveedor de modelo como respaldo (D6) **solo después** de resolver la autorización de tratamiento para ese proveedor (CLAUDE.md §5).

   **Avance del 31/10/2026 (sin desplegar)** — tres decisiones que el usuario delegó ese día («te lo dejo a ti», «decide tú»):
   - *El reloj descubre las empresas en la base.* `reloj.tenants_conocidos` lee las filas activas **y con config cargada** de `asistente.tenant_config` (`db.tenants_activos`), y el reconciliador usa el mismo listado. *Lo de "con config cargada" vino del despliegue* (01/11/2026): el reloj de producción listó, además de `rapilink`, cuatro empresas `prueba-*` que dejaron el 06/10 pruebas cortadas antes de limpiar —fila con la config vacía por defecto, organización activa en el CRM, 26 conversaciones—; las salteaba con un error por vuelta. Ahora el listado pide lo mismo que `fuente.desde_base` (config distinta de `'{}'`), y las 33 pruebas que siembran empresas se niegan contra una base que no sea local (`tests/base_local.py`). Antes listaba `tenants/*.config.yaml` de la imagen: una empresa dada de alta desde la plataforma no recibía ningún trabajo del reloj hasta un commit y un redespliegue, y una dada de baja los seguía recibiendo. **Sin base no atiende a nadie**: el listado no cae al YAML. Si cayera, `fuente.cargar` serviría después la config del archivo, que nadie puede editar, para trabajos autónomos. (Si la base se cae *entre* el listado y la carga, `fuente.cargar` sí degrada al YAML como siempre; lo frena el interruptor de autonomía, que falla cerrado.) `activo = false` frena al reloj, no a los turnos: el turno no filtra por esa columna. Prueba: `tests/test_reloj_empresas_desde_la_base.py`, contra Postgres real, con 3 mutaciones cazadas. De paso, `test_reloj.py` estaba en rojo desde el 27/10 (`vincular_caso_externo` declara la credencial de importación, pero la usa el turno, no el reloj), y quedó en verde nombrando esa excepción.
   - *El dominio del webhook es de la instalación.* El usuario decidió que al salir a producción pasa a ser un dominio de Dexter. Ningún dominio de producción está escrito en el código (medido con `grep`), así que el cambio es de operación, con sus pasos en DESPLIEGUE.md §4.d: los dos dominios conviven hasta que Meta y los teléfonos de campo dejan de usar el viejo. Lo único que estaba atado a la empresa era la pantalla de WhatsApp, que le pedía «Tu dominio» al administrador del ISP para armar la URL de Meta. Con el dominio de Dexter, ese administrador no tiene cómo saberlo: ahora sale de `WEBHOOK_BASE_URL` (frontend `PRIVATE_WEBHOOK_BASE_URL`), y la pantalla muestra la URL entera. Pruebas: `canal-whatsapp-webhook.test.js` y `webhook-servidor.test.js` (la carga real de la página, con una mutación cazada).
   - *El motor se queda en un proceso.* Un turno pasa casi todo su tiempo esperando al modelo (4,7-12 s) y a los sistemas del ISP, y esa espera la absorben los hilos. Varios procesos no agregan capacidad: obligan a mover a la base el candado por conversación (`pg_advisory_lock`), el cupo por empresa y la coherencia del historial, en el archivo más grande del repositorio. **Se reabre** cuando se mida CPU saturada en el motor, o cuando haga falta una segunda réplica por disponibilidad. **Lo que sí se arregló es lo que ese proceso perdía**: el webhook le contesta 200 a Meta antes de atender, y Meta no reintenta. Medido con el mismo gunicorn de producción: el SIGTERM de un despliegue hacía salir al worker en el acto, y el hilo del turno moría a mitad, sin respuesta al cliente y sin una línea en el log. Ahora el turno, la devolución a la IA, la traza y la autonomía ganada se lanzan por `nucleo/canales/en_vuelo.py`, y gunicorn los espera al salir (`nucleo/canales/gunicorn_conf.py`, con `graceful_timeout` 40 y `stop_grace_period` 55): hasta 35 s, o lo que quede hasta los 40 desde el SIGTERM si gunicorn ya gastó tiempo esperando peticiones HTTP — un solo reloj, para que el resumen llegue al log antes del SIGKILL. La espera vuelve a mirar hasta que no quede nadie, así que también alcanza a la traza que un turno lanza al terminar. El que no alcanza a terminar queda **nombrado** en el log por la huella de su mensaje o el id de su conversación. La autonomía ganada **no empieza** un efecto con el proceso saliendo: la propuesta queda para una persona. gunicorn queda fijado en 26.0.0 porque la espera depende de su orden de apagado. Prueba: `tests/test_turnos_en_vuelo.py`, con dos corridas contra gunicorn real en la imagen del motor: el turno termina (el apagado espera 5,2 s), y con una petición lenta de 20 s y un turno de 60 s, el corte queda escrito y el proceso sale a los 37,2 s, antes del SIGKILL. *Lo que corrigió la auditoría independiente del mismo día* (la primera versión): miraba una sola foto de los hilos y dejaba afuera la traza; contaba sus 35 s aparte de los que gunicorn ya había gastado, y un `/chat` lento la hacía morir sin escribir el resumen; el nombre del hilo iba como texto y la redacción lo tapaba cuando la huella traía siete dígitos (~11 %); la autonomía dormida podía despertar con el SIGTERM ya recibido y empezar un reinicio que el tope cortaba; y dos guardas (`test_registro_sin_pii`, `test_identidad_de_conexion`) quedaban en rojo. **No resuelve**: un turno más largo que lo que queda de los 40 s, ni un proceso que muere sin SIGTERM (memoria agotada, SIGKILL). Para eso habría que guardar el mensaje **antes** de contestarle a Meta, y eso es persistir el texto del cliente antes del turno: decisión aparte, con revisión de PII.

**En paralelo, sin ola:** el CI corre las pruebas con Postgres y el deploy deja de publicar con una guarda en rojo (D1, D2). Cuantas más acciones salgan solas, más cara es una regresión que nadie vio.

**Qué no se hace, con su motivo:**

- **Canal telefónico de voz.** Duplicaría el motor de atención por un canal que WhatsApp ya absorbe en estos clientes, y exige un tercero nuevo con su análisis legal. Reabrir si una empresa demuestra que la mayoría de su volumen entra por teléfono.
- **Autonomía para `registrar_pago`** por el camino de §2: su efecto contable no lo verifica ningún endpoint de forma independiente. Reabrir con un cruce contra el extracto bancario.
- **Bajar los contrapesos** (recontacto, satisfacción) para mostrar un número principal más alto.

**Riesgos que esta decisión deja escritos:**

- **Transcripción con OpenAI.** El usuario decidió el 30/10/2026 que la autorización que firma el cliente la cubre (RNF-01). Para cada empresa nueva, su autorización tiene que cubrir a los proveedores de modelo y de transcripción antes de encenderlos.
- **El régimen de protección de usuarios de telecomunicaciones** probablemente exige que el usuario pueda llegar a una persona (INFERIDO, no verificado contra la norma). El diseño ya lo cumple —`frases_pide_humano` lo detecta en código— y la tesis no lo toca.

**Lo que la reabre:** que el tablero de la Ola 1 muestre que la resolución sin persona no sube con las olas 2 y 3 (la tesis sería falsa para este producto), o que una empresa cliente pida explícitamente lo contrario de la autonomía ganada. **Reabierta el 02/11/2026 por el dueño del producto (§8.18)**: el objetivo y el principio de autonomía de esta sección quedan reemplazados por los de §1 y §2; las olas y su código siguen.

### 8.18 DECISIÓN — reemplazar la mano de obra humana; una persona solo en lo crítico (02/11/2026)

**Quién la tomó.** El dueño del producto, de forma explícita: *"este software yo lo que quiero es reemplazar la mano de obra humana lo más posible"*, y *"solo necesito humano o aprobación en las tareas críticas que repercuten daños para la empresa"*. Pidió además que quede escrito para que ninguna sesión vuelva a razonar al revés.

**El error que la originó.** El 01/11/2026, preguntado si el Supervisor trabaja como una persona frente al computador, una sesión respondió que "a propósito no actúa con libertad" y que "la autonomía se gana con evidencia". El dueño ya había corregido ese criterio el 30/10 (§8.17), y la corrección había quedado a medias por tres caminos, medidos ese día:

| Dónde seguía el criterio viejo | Qué decía |
|---|---|
| Este PRD, §2 | "Se vende como capacidad y no como **reemplazo de personal**" — lo opuesto del objetivo |
| Este PRD, §2, el principio | Toda acción empezaba en "una persona aprueba" y solo se soltaba tras medir aprobaciones empresa por empresa: lo crítico y lo trivial con la misma vara |
| La copia principal del repositorio (`C:\wisphub\dexter`), en otra rama y **172 commits atrás** de producción | Su CLAUDE.md, lo primero que lee una sesión que arranca ahí, seguía diciendo "crecer en alcance, **no en autonomía**… más cosas que el modelo decide solo: no" |

**La decisión.**

1. **Objetivo** (§1): reemplazar la mano de obra humana de un ISP en el mayor porcentaje posible.
2. **Principio** (§2): autónomo por defecto; una persona aprueba solo lo crítico, con la definición cerrada de cinco casos de §2.
3. **La garantía pasa de la persona al código**, no desaparece: frontera, precondiciones, idempotencia, auditoría, verificación posterior, interruptor que falla cerrado, y los contrapesos de recontacto y satisfacción.
4. **La autonomía ganada (Ola 3) queda como la puerta de lo crítico**, no de todo.

**Lo que no cambia.** Las reglas de seguridad de CLAUDE.md §4–§5 (listas blancas, redacción, guardia de salida, frontera de ocho pasos), el derecho del cliente final a pedir una persona (§10), y "el modelo compone, el código calcula".

**Lo primero, encontrado el mismo día: en producción no sale nada solo.** Tres llaves cerradas a la vez, cada una suficiente para frenar toda escritura autónoma **y** toda irreversible aprobada por una persona (`frontera.critica` también exige la etapa): `AUTONOMIA_2_ACTIVA` no llegaba al motor (no estaba en `docker-compose.prod.yml`), B-7 sigue abierto (el secreto de firma de JWT en un GUC de la base) y no hay autorizaciones por herramienta. Lo dejó escrito la ficha de `revision-del-cierre` el 31/10 («en producción hoy no cierra nada»), y la Ola 3 se construyó encima sin que eso se moviera. Abrirlas es la fase 0 de `SPEC/objetivos/reemplazo-de-mano-de-obra.md`; sin eso, quitar aprobaciones no cambia nada en producción.

**Lo que hay que revisar contra este principio.** El dueño delegó estas decisiones el mismo día («de aquí adelante te lo dejo a tu decisión»); el orden y el estado viven en la ficha del objetivo:

- **Qué herramientas piden aprobación.** El catálogo de Rapilink pide aprobación humana en 15. Contra la definición de §2: son críticas `registrar_pago`, `agregar_promesa_pago`, `registrar_promesa_y_reactivar` (dinero), `cambiar_tipo_onu`, `activar_catv` (servicio que no se recupera solo / que no se paga) y `cancelar_solicitud_servicio` (una venta). **No** lo son `reiniciar_ont` (el equipo vuelve solo; ya tiene precondiciones en código y tope de uno por equipo por día) ni las ocho de tickets de WispHub (crear, responder, actualizar, completar, adjuntar, cerrar: un ticket se reabre).
- **Las tareas del Supervisor.** Cada una de las diez nacía apagada y una persona la encendía. *(Hecho el 12/11/2026, §8.23: sin una fila escrita, una no crítica cuenta como delegada en toda empresa —no solo en las nuevas— y la que una persona apagó se respeta. Reemplazó a `encender_las_no_criticas` del 04/11, que nunca se desplegó.)* Las que no son críticas —pasar a Despacho, armar la jornada, crear y publicar las órdenes, cargar el material, ubicar los asuntos, revisar solo cada hora, cerrar lo que el proveedor ya cerró con diagnóstico— deberían nacer encendidas en una empresa nueva, con la persona pudiendo apagarlas.
- **La cabecera de `operaciones/supervisor.py`** dice "SHADOW MODE: observa, analiza, propone. No ejecuta", y el mismo archivo ya ejecuta las tareas delegadas: describe un Supervisor que ya no existe y le enseña lo contrario a quien lo lea.
- **Que el Supervisor mire lo que no tiene programado.** Hoy solo ve las ~20 situaciones que tiene escritas; lo demás no existe para él. Una persona frente al computador nota lo raro aunque nadie se lo haya dicho.

**Hecho el mismo día, y lo que se encontró al hacerlo** (estado y orden en `SPEC/objetivos/reemplazo-de-mano-de-obra.md`):

- **La autonomía estaba apagada en producción desde el 22/09**, y no solo para lo nuevo: con la etapa de Autonomía 2 sin llegar al motor, B-7 abierto y cero autorizaciones, ninguna escritura hacia afuera salía sola —ni siquiera un reinicio aprobado por una persona—. Medido en la bitácora de la frontera: 63 pedidos de WiFi, 15 cierres del Supervisor, 11 tickets de caso y 6 comprobantes frenados en 45 días. El 02/11 quedaron abiertas las tres llaves (B-7 sin rotar el secreto todavía: va junto con las contraseñas de base que quedaron en transcripciones) y autorizado el primer grupo.
- **`reiniciar_ont` se declara no crítica** (`critica: false`) y puede salir sola sin evidencia previa, con su cadena intacta.
- **La autonomía pasa a decidirse por agente y a controlarse en `/agentes`** (pedido del dueño al ver `/capacidad`: «eso no debería ir en cada agente… con un agente sí pueda reiniciar y otro no»). Migración `202611021200_autonomia_por_agente.sql`; el último metro compara la promoción del agente que pidió la acción.
- **`Herramienta.roles_permitidos` no lo consulta nada del runtime**: quién usa una herramienta lo decide `puede_consultar` de cada agente. Encontrado al construir lo anterior (la primera versión validaba contra `roles_permitidos` y habría rechazado justo al agente que reinicia). Queda como deuda: o se elimina el campo, o se exige coherencia con `puede_consultar` al cargar.
- **Crear un agente deja de pedir un desarrollador**: el formulario de `/agentes` en cuatro pasos, con qué temas atiende y la conexión al router, la verificación de identidad y lo que nunca revela, y las herramientas por lo que hacen. Un agente de clientes recibe sola la herramienta de derivar.
- **La tarjeta del Supervisor NOC decía «no ejecuta ninguna acción»** —falso desde octubre, y una prueba lo exigía—. Corregida, con lo que hace solo leído en vivo.
- **Lo que cambió la auditoría de frontera del 04/11/2026** sobre las tareas que nacen encendidas, la criticidad editable y los extras del formulario (sin caminos nuevos que salten la frontera; 1 alto, 3 medios, 4 bajos):
  - *Alto — un agente de clientes sin verificar con datos de clientes.* Con la verificación apagada el motor baja el nivel exigido a 0 y todas las herramientas del agente quedan abiertas; el formulario puso eso a un clic. Ahora el editor (`_comprobar_sin_verificar`) solo le deja a ese agente lo **seguro sin verificar por construcción**: verificar o confirmar identidad, derivar, habilidades, documentación, los catálogos internos, lo que exige la identidad inyectada (sin sesión verificada falla cerrado) y lo marcado `apta_sin_verificar` en el archivo. **Lo que el agente ya tenía se respeta** (Ventas: la consulta por cédula devuelve solo una pista del nombre, y cancelar exige el nombre confirmado y una persona): lo que no puede es sumar una nueva. El formulario avisa antes y no deja guardar. No es regla del esquema a propósito: rechazaría la config que hoy carga producción.
  - *Medios.* Volver crítica una acción **apaga en la base** la autonomía que se le dio sin evidencia (antes solo la dejaba sin efecto quien leía la config nueva: el reloj con su caché o el último metro de `frontera.critica`, que recibe solo el nombre, la seguían viendo vigente); una ganada con evidencia no se toca. El último metro del motor recibe la herramienta. Una herramienta que escribió el modelo en un chat entra al catálogo **crítica y marcada** (`nacio_de_propuesta`): sus comprobaciones no las revisó nadie, y la pantalla no la puede declarar no crítica. Y *pasar a Despacho con las correcciones* **sigue naciendo delegada** —no es ninguno de los cinco casos—; se corrigió lo que se decía de ella: las tareas del CRM las frena el nivel de la empresa (arranca en 0; exigen 3) y el interruptor, **no** la frontera del motor.
  - *Bajos.* Crear y editar un agente exigen ADMIN y el autor de la sesión también en el motor, y quién lo hizo —y si verifica identidad— queda en el log; «Marcarla no crítica» aparece solo donde el motor lo aceptaría. Lo que esta auditoría anotó sobre el alta —tareas delegadas a nombre de un superusuario de la plataforma— dejó de existir al integrarse el 13/11/2026: el mecanismo del 12/11 no escribe filas al dar de alta. **Anotado, no resuelto**: la pantalla de nivel todavía no lista qué tareas delegadas empiezan a actuar al subir a 3.

**Lo que la reabre:** que el dueño del producto decida otra cosa. Ninguna sesión la reabre por su cuenta; una medición que muestre daño (recontacto o satisfacción que empeoran con una acción autónoma) se corrige devolviendo **esa acción** a aprobación, no reinstalando la persona en todo.

### 8.19 DECISIÓN — la integración con SmartOLT, revisada contra su API de octubre 2026 (10/11/2026)

**Qué lo originó:** SmartOLT reescribió su documentación («Updated October 2026»: eventos en tiempo real, acciones asíncronas, historial de estado, búsqueda por MAC, cupos nuevos). Se revisó la integración en tres pasadas —el contrato documentado, el mapa de cada llamada del código, y una revisión en contra de las propuestas— y se midió en vivo lo que decidía algo (`cli/medir_smartolt_octubre.py`, solo lectura; resultados en la skill `smartolt-api`). La revisión encontró que lo más urgente no eran las funciones nuevas sino defectos de hoy.

**Lo que se corrigió:**
- **Una verificación solo se cerraba si el cliente volvía a escribir.** Si el reinicio andaba y el cliente no contestaba —el caso feliz—, la conversación no se cerraba nunca y la herramienta perdía la autonomía ganada (3 sin resolver de más de una hora). Ahora el reloj del motor las mide a los 15 minutos del plazo con la sesión guardada (`nucleo/seguimiento/verificaciones_vencidas.py`): confirmada, la conversación puede cerrarse; sin efecto, pasa a una persona y la herramienta pierde la autonomía.
- **`activar_catv` y `cambiar_tipo_onu` daban la acción por hecha con un HTTP 200.** La documentación nueva dice que `enable_catv` puede quedar en cola (`queued: true`). Ahora releen `catv` después (configuración, `verificacion:`), y con eso **pueden ganar autonomía**, que antes era imposible (`efecto_no_verificable`). El prompt de soporte dejaba de contradecir a la herramienta: decía «cuéntale que ya quedó activado».
- **En una caída masiva se podía agotar el acceso a SmartOLT.** `consultar_incidente_red` bajaba el inventario entero (11,7 MB, con datos de toda la base) en cada conversación del puerto caído, y ese export tiene un cupo propio de 15 por hora que bloquea. Ahora pide solo el puerto, paginado y sin datos de clientes, con un minuto de memoria: un puerto caído cuesta una consulta por minuto, no una por cliente. El inventario por nombre pasó de cada 5 minutos a cada hora, y la prueba de conexión de Ajustes dejó de usar el export.
- **El reintento con el serial hexadecimal corría ante cualquier error**, también en escrituras, y su 400 tapaba el error real (un 5xx que pudo haber reiniciado el equipo quedaba como un 400 permanente). Ahora solo ante un rechazo del identificador. Un 429 es su propio error: el agente no reintenta en el turno y la auditoría lo cuenta aparte (`LIMITE_DEL_PROVEEDOR`).
- **Una OLT inalcanzable se leía como «sin caídas»**: la herramienta de flota descartaba `unreachable_olts` y `stale`, y la detección salteaba la marca. Ahora una OLT inalcanzable abre una situación con riesgo alto en el Supervisor.
- **La estabilidad del enlace** pasó al historial de estado (0,3 s contra ~10 s; antes contaba la ventana desde la última caída y no desde ahora, solo veía 10 eventos y fallaba con las ONUs de serial hexadecimal). Si SmartOLT no tiene datos de la mitad de la ventana, no afirma «estable».
- Los sondeos del Supervisor llevan una demora al azar (pedido del proveedor) y las páginas piden 100, el máximo (200 se recortaba sin avisar).

**Lo que se agregó:** `--buscar-mac` en `cli/proponer_sn_onu.py`: la OLT dice detrás de qué ONU vio la MAC que WispHub tiene del cliente. Es una tercera señal para los clientes sin serial: confirma o desmiente lo propuesto y propone para revisión; la escritura sigue siendo de una persona.

**Lo que se decidió no hacer, con su número:** la detección de ONUs suspendidas (medido: 2 en toda la red) y la alerta de batería de la OLT (una de las dos OLT no reporta tensión). Las acciones masivas asíncronas: Dexter actúa de a un cliente.

**Lo que queda para después, con lo que hace falta:** el receptor de eventos (webhook) para enterarse de una caída sin sondear. Se verificó que la clave de Rapilink sirve para eventos. Va en el motor, al lado del webhook de WhatsApp, empezando por `pon.*` y `olt.*` (que no traen datos de clientes), guardando el evento antes de responder y con el sondeo como respaldo. Es un objetivo propio.

### 8.20 DECISIÓN — Lo que la Bandeja tomó de WhatsApp Business (11/11/2026)

**El error que la originó.** Revisando la Bandeja contra otros programas de chat (pedido del usuario, 11/11/2026), aparecieron dos clases de huecos. La primera era un defecto: la **ubicación**, la **tarjeta de contacto** y la **reacción** del cliente llegaban vacías o como «no puedo leer», y el cliente quedaba sin respuesta. La segunda eran funciones de trabajo que el equipo tenía que suplir de memoria: saber qué no leyó nadie, marcar un chat, repetir los mismos textos y encontrar un mensaje viejo.

**Lo que se construyó:**

1. **Ubicación, contacto y reacción.** El canal los convierte en un aviso de texto fijo (`nucleo/canales/avisos.py`) que el turno sí entiende.
   - La ubicación lleva nombre, dirección y coordenadas. La pantalla ofrece «Ver en el mapa», un enlace que abre la persona (no pasa datos a un tercero por sí solo).
   - Del contacto van solo el nombre y los teléfonos, hasta 5.
   - La reacción cita el mensaje reaccionado, que se busca **solo en el chat de quien reacciona**.
   - Ninguno de los tres avisos se usa para buscar en la documentación ni se guarda en `unanswered_queries`, porque no son preguntas y llevan datos.
2. **No leídos.** La columna `conversations.leida_hasta` (migración `202611111200`) se cuenta por chat. Abrir el chat lo marca leído.
   - Un mensaje del cliente que llega mientras alguien tiene el chat abierto **no nace leído**: la marca retrocede en la misma transacción.
3. **Etiquetas del equipo.** Se aplican por chat, con color, desde un catálogo editable en Ajustes → Bandeja (`Conversaciones.etiquetas_del_equipo`). La tabla `etiquetas_de_chat` (migración `202611111201`) tiene RLS forzado y es fail-closed: una etiqueta que no está en el catálogo no se guarda.
4. **Respuestas rápidas con «/».** El catálogo se edita en Ajustes → Bandeja (`Conversaciones.respuestas_rapidas`): atajo, texto de hasta 1.000 caracteres y un máximo de 100 por empresa.
5. **Búsqueda en el contenido de los mensajes.** Admite de 3 a 100 caracteres y devuelve hasta 30 resultados.
   - Filtra por la vista de canales **antes** del tope; si no, 30 mensajes de prueba escondían el real.
   - Medido: 35 ms de mediana sobre 2.000 mensajes sembrados. No está medido con el volumen de producción.

**Decisiones tomadas en el camino**, del auditor independiente (H5 y H6):

- **Los no leídos se muestran solo cuando hay una persona en el caso**, es decir con el chat «Por atender» o «En atención». Un chat que la IA atiende no le pide nada a nadie, y marcarlo en negrita entrena a ignorar la negrita. La regla vive en el frontend (`lib/conversaciones/lectura.js`), al lado de la que decide las pestañas, porque «persona en el caso» no existe en el motor. Copiarla sería una segunda definición de las pestañas. La cuenta del motor sigue siendo la cruda.
- **Una reacción sin conversación abierta no abre ninguna y no se contesta.** Antes, un 👍 a «¡Gracias por escribirnos!» abría una conversación nueva y la IA la contestaba. Si la consulta falla, la reacción va al turno como hasta hoy: perder una respuesta es peor que contestar un 👍 de más.

**Orden de despliegue, obligatorio.** Las dos migraciones van por el ledger **antes** del push. El listado, los mensajes y «leída» las leen, y sin ellas responden 500: la Bandeja entera cae. A propósito, no se hizo tolerante a una migración ausente. La config no hace falta cargarla, porque los tres campos nuevos nacen vacíos.

**El teléfono de un tercero no sale al proveedor del modelo** (decidido por el dueño el 11/11/2026, el mismo día). La autorización de tratamiento (RNF-01) la firma el cliente y cubre **sus** datos. La persona de una tarjeta de contacto no firmó nada, y que el cliente la comparta no equivale a que esa persona autorice.

- **Qué recibe el modelo:** el nombre y los últimos 4 dígitos («número terminado en 4567»). Le alcanza para responder con naturalidad, y hoy ninguna herramienta usa un teléfono ajeno.
- **Qué ve el equipo:** el número entero, que queda guardado y aparece en la Bandeja. Ahí lo usa la empresa dentro de su propia operación, sin mandarlo a un tercero.
- **Dónde se recorta:** en `nucleo/modelo/cliente.py::chat`, por donde pasa **toda** llamada a cualquier proveedor. Desde la base, el número vuelve al modelo por el historial, los resúmenes y la cita de una reacción, así que no alcanza con recortarlo donde se arma el aviso.
- **Lo que no toca:** el número que escribe el propio cliente es suyo y pasa entero.
- **Guarda:** `tests/test_contacto_sin_telefono_al_modelo.py`.

**Lo que queda abierto:** la búsqueda con el volumen real de mensajes.

**Lo que la reabre:** una medición de que la negrita en los chats de la IA hace falta, o que una empresa pida que una reacción tardía abra caso.

### 8.21 DECISIÓN — La Bandeja no paga una conexión por lectura, ni ocho viajes por conversación (11/11/2026)

**El error que la originó.** Reportado por el usuario: *"a veces demora en cargar la bandeja y conversación"*. El «a veces» era la pista: no era un costo fijo sino **contención**. Medido en el código y contra un Postgres local con 600 conversaciones y 15.000 mensajes:

| Qué | Medido |
|---|---|
| La consulta de la cola, ejecutándose en Postgres | **6 ms** |
| Abrir la sesión (conectar, resolver la organización, bajar de rol), que cada lectura pagaba porque `sesion()` abría una conexión nueva cada vez | **32 ms** |
| Lecturas al motor por vuelta de la cola, cada 8 s por pestaña | 3 sesiones + la pregunta «¿de qué empresa es esta organización?», que el frontend repetía en **cada** request |
| Lecturas al abrir una conversación | **8 al motor en paralelo** (una sesión cada una) + 3 a sistemas externos que tardan segundos |
| Hilos del motor | 8, compartidos con los turnos de WhatsApp |
| El `load` de la cola | **sin plazo**: SvelteKit no cambia de pantalla hasta que termina |

Dos personas abriendo un chat ocupaban más hilos de los que había; la cola de la tercera esperaba detrás, sin plazo, y la Bandeja quedaba «cargando» sin decir nada.

**Lo que se decidió y se construyó:**

1. **Un pool de conexiones en el motor** (`nucleo/persistencia/db.py`, «EL POOL DE CONEXIONES»). La garantía de aislamiento no se afloja: el rol y el tenant son locales a la transacción, que `sesion()` siempre termina antes de devolver la conexión. `tests/test_pool_conexiones_base.py` lo mide contra Postgres real: lo que vuelve al pool está en el rol de conexión, sin tenant y sin transacción, también después de una sesión que falla; y la siguiente sesión de otra empresa sobre la misma conexión ve solo lo suyo. El camino del interruptor sigue con conexión propia y timeout corto (falla cerrado rápido). Sin el paquete, o con `DB_POOL=0`, vuelve a una conexión por sesión. **Medido:** la sesión baja de 32 a 12 ms; cada lectura de una conversación, de ~40 a ~15 ms.
2. **Una lectura menos por vuelta de la cola**: cuándo nació cada conversación viaja en la misma fila, no en una segunda consulta.
3. **El frontend recuerda cinco minutos de qué empresa es cada organización** (`lib/server/v2/tenant.js`). Solo recuerda respuestas positivas: una empresa recién configurada no espera a que venza nada. Era la mitad de lo que el motor atendía por la Bandeja.
4. **El `load` de la cola tiene plazo** (10 s) y lo dice; el sondeo de 8 s la vuelve a pedir solo.
5. **El motor pasa de 8 a 16 hilos** (`docker-compose.prod.yml`). Mismo proceso y mismo modelo de concurrencia que decidió §8.17 (D4): lo que cambia es cuántas esperas caben a la vez. El pool va a la par (`DB_POOL_MAXIMO`, 16).
6. **Abrir una conversación es un solo viaje al motor** (`GET /conversaciones/<id>/apertura`): los ocho paneles que salen de la base llegan en una respuesta y ocupan un hilo, no ocho. Las rutas viejas siguen, con una sola definición de cada cuerpo, para que convivan frontend y motor de versiones distintas durante un despliegue: si el motor no conoce `apertura`, la página vuelve a las ocho lecturas. Un panel que falla llega en `null` y el resto igual; sin el hilo, 500 como hoy. Guardas: `tests/test_apertura_conversacion.py` (cada clave es byte a byte el cuerpo de su ruta; ninguna lectura se duplica) y `[id]/apertura-carga.test.js`.

**Lo que no se hizo, y por qué.** No se cambió el sondeo por WebSocket ni por eventos: es otro objetivo y el costo que había era de conexiones y de hilos, no de frecuencia. No se midió en producción: el log de acceso del motor lleva la duración de cada pedido (`%(L)s`), y esa es la medición que confirma o desmiente esto después del despliegue.

**Lo que la reabre:** que el log de acceso siga mostrando lecturas de la Bandeja por encima de un segundo con el pool activo (buscar `[plazo]` en el log del frontend y `/conversaciones` en el del motor), o que el pooler rechace conexiones (el `max_size` del pool por proceso tiene que caber en el `default_pool_size` de Supavisor).

### 8.22 DECISIÓN — La sesión de la plataforma no se cierra sola: solo la cierra un rechazo del backend (11/11/2026)

**El error que la originó.** Reportado por el usuario: *"se cierra sesión en la plataforma después de un tiempo"*. No era el refresh token venciendo (dura catorce días y se rota en cada uso): leyendo `hooks.server.js` aparecieron dos caminos que **borraban las cookies** sin que ninguna credencial hubiera vencido, y los dos se activan justo al cumplirse la hora del access token, cuando la Bandeja sondea cada 8 s y abrir una conversación dispara varias lecturas a la vez:

| Camino | Qué pasaba |
|---|---|
| **La carrera de la rotación** | El backend rota el refresh en cada uso y pone el anterior en lista negra al instante. El primer pedido que llegaba con el access vencido renovaba; cualquier otro que ya había salido del navegador con las cookies viejas —y llegaba un instante después— renovaba con el refresh quemado, recibía 401 y el código borraba las tres cookies, **las recién emitidas incluidas**. La deduplicación «en vuelo» solo cubría los pedidos que se solapaban con el primero |
| **La demora tratada como rechazo** | Si el backend no contestaba la verificación en 8 s se renovaba a ciegas; si tampoco contestaba la renovación, se borraban las cookies. Una Bandeja lenta (§8.21) a la hora en punto era un cierre de sesión |

Ninguna prueba podía verlo: el hook no se puede importar fuera de SvelteKit, así que doscientas líneas de autenticación corrían sin una sola prueba.

**Lo que se decidió y se construyó** (`django-crm/frontend/src/lib/server/sesion.js`; el hook queda de dos líneas y la llama):

1. **El proceso recuerda tres minutos qué refresh rotó y qué par salió en su lugar.** Quien llega con el refresh viejo recibe los mismos tokens nuevos, sin ir al backend. Es lo que el backend no puede hacer —su lista negra es inmediata y eso está bien— y no afloja nada: el que presenta el refresh viejo es el mismo navegador, el único que lo tuvo.
2. **Se renueva dos minutos antes de vencer**, en un pedido que todavía tiene sesión: los pedidos que lleguen con el access viejo durante la rotación lo tienen vigente y no necesitan renovar nada. Si esa renovación anticipada falla, la sesión vigente sigue valiendo lo que le queda.
3. **«Sin respuesta» ≠ «inválido».** La verificación ahora dice cuál de las dos fue (`verificarTokenDetallado`). Sin respuesta del backend no se renueva a ciegas ni se borra nada: el pedido falla con **503** («la plataforma no responde; tu sesión sigue abierta») y el siguiente vuelve a intentar con las mismas cookies. Sigue siendo fail-closed —sin respuesta no hay sesión en *ese* pedido—; lo que ya no hay es destrucción de credenciales que todavía valen. **Solo un 401/403 explícito del backend cierra la sesión.**

Guarda: `sesion.test.js` recorre `atenderSesion()` entera con el backend doblado, reproduce la carrera (el segundo pedido llega con el refresh ya quemado) y la demora, y afirma sobre las cookies y la respuesta; verificada hacia atrás con dos mutaciones (sin la memoria de rotación, cae la de la carrera; tratando la demora como rechazo, cae la de la demora). El rechazo legítimo sigue cerrando la sesión y sigue probado.

**Lo que no se hizo.** No se tocó el backend ni la rotación: la lista negra inmediata es la garantía contra un refresh robado y se queda. No se midió en producción —el log del frontend tiene la línea `Token refresh failed:` con `status=401` para el camino 1 y con `ECONNABORTED`/`ECONNREFUSED` para el 2; desde este cambio el rechazo se registra como `sesion_refresh_rechazado`—. **Lo que la reabre:** que una sesión se cierre sin que el log muestre un `sesion_refresh_rechazado` justo antes.

### 8.23 DECISIÓN — Auditoría del menú: las pantallas del ISP son islas, y lo que se marca para enseñar no llega (12/11/2026)

**Lo que la originó.** Pedido del dueño: recorrer cada sección del menú, cómo funciona, cómo se engrana con las demás, qué está mal y qué falta, «la idea es ser un gran software». Se hizo con ocho agentes de solo lectura en paralelo (uno por grupo del menú y uno transversal) y la evidencia completa, con `archivo:línea`, quedó en [SPEC/AUDITORIA_MENU_2026-11-12.md](SPEC/AUDITORIA_MENU_2026-11-12.md). Seis conclusiones: las pantallas de Dexter no se enlazan entre sí (el ticket no volvía a la Bandeja; Instalaciones, Inventario y Centro de mando no salen a ningún lado); no hay una identidad única del cliente (cinco representaciones sin clave de unión); siguen existiendo aprobaciones humanas para trabajo no crítico (Supervisor NOC en `NIVEL_OBSERVAR`, `pre_close` de tickets, factibilidad); lo que el equipo marca para enseñarle a Dexter no llega (ejemplos del Manual sin lector, revisiones aprobadas sin efecto, Base de conocimiento fuera del RAG); un tercio del menú es herencia del CRM sin alimentación propia; y la ficha del cliente se ve completa sin mirar el rol.

**Lo que se decidió y se hizo el mismo día** (veinte arreglos chicos; detalle en el documento): resolver una revisión del Manual es de ADMIN en el servidor; el indicador de ingesta de Documentos llega a la pantalla (la capa servidor lo dejaba caer, con prueba); Hoy pide la cola con el mismo tope que la Bandeja; desde el ticket se abre la conversación; ningún error le nombra una variable de entorno a la persona; los títulos respetan la terminología del tenant como el menú; y una docena de textos que mentían o mandaban a pantallas inexistentes.

**Lo que se decidió NO hacer todavía, y queda como lista ordenada en el documento (§4):** lo grande se decide con el dueño porque reordena pantallas y autonomía: invertir el defecto del Supervisor NOC, pre-factibilidad automática, ficha del cliente por `id_servicio`, cerrar el bucle del Manual hacia los casos dorados, podar el menú heredado, y las dos violaciones de §3.3 (textos de escalamiento solo por YAML; variables de empresa sin pantalla). **Lo que la reabre:** cada ítem de esa lista se cierra con su hash en el propio documento.

---

### 8.23 DECISIÓN — Una orden no cierra sola cuando el trabajo reportado no explica el ticket (12/11/2026)

**El pedido del usuario**, después de ver la primera pantalla donde el ticket y el reporte del técnico aparecían juntos:

> *"el supervisor debe tener el conocimiento de su trabajo y debe saber identificar y relacionar lo que escribe el técnico. Debe haber relación entre el asunto, la descripción del ticket y la respuesta del técnico. No puede haber una respuesta correcta en un asunto que ni por ahí iba al caso."*

**El hueco, medido.** `campo/revision_del_cierre.py::revisar()` evaluaba **ocho puntos** —checklist, reporte, servicio, medición, material, fotos, potencia, rango— y **ninguno miraba el ticket**. Los campos estaban en la orden (`resumen`, `diagnostico_previo`) y la revisión no los leía, así que un técnico podía escribir cualquier cosa coherente consigo misma y los ocho daban verde: no había contra qué compararla.

Es el mismo hueco que el del **06/11** con las fotos —*"el hueco era de información, no de poder: el botón ya existía, pero esta lista mandaba solo el id y el título, así que no había con qué comparar"*— con texto en vez de imagen, y se cierra igual: dando con qué.

**El caso real, capturado en producción el 12/11/2026** apenas salió la pantalla:

| | |
|---|---|
| **Se pidió** | *"El cliente pide el cambio de router wifi como gestión comercial/técnica, **no por una falla**: el equipo está **en línea y con señal buena**."* |
| **Qué hizo** | *"Potencia al llegar: **-50.0 dBm**. Qué encontró: **fibra partida** antes del conector."* |

Las dos cosas no pueden ser ciertas a la vez, y **los ocho puntos estaban en verde**. La orden se podía cerrar.

**Lo que se decidió.** Un noveno punto, que compara los dos lados con el modelo y vale `True` o `None`, **nunca `False`**:

| Veredicto | Punto | Efecto en la orden |
|---|---|---|
| El reporte explica el ticket | `True` | no estorba |
| **Contradicción, o no se pudo juzgar** | **`None`** | **veredicto `REVISAR`: no cierra sola** |
| No se cotejó, o la empresa lo tiene apagado | el punto no aparece | como antes |

**Por qué `None` y no `False`, y por qué aun así se cumple lo que el usuario pidió.** La decisión del **31/10/2026** (`campo/inspeccion_visual.py:24-36`) dice que un punto de IA en `False` produce `NO_CERRAR`, y eso le daría a la IA el poder de **negar el trabajo de un técnico**. No se invierte. Pero `None` produce `REVISAR`, y una orden en `REVISAR` **no entra al cierre automático**: la contradicción frena la orden para que la mire una persona, sin que ninguna IA repruebe a nadie.

**Lo que el punto no puede hacer: acusar.** Que dos textos se contradigan no prueba que alguien mintió. El diagnóstico pudo quedar viejo, el cliente pudo tener dos problemas, la fibra pudo partirse entre el diagnóstico y la visita. La instrucción al modelo se lo prohíbe con todas las letras, porque sin eso contesta como fiscal. **Nombra la contradicción; no la resuelve.**

**La asimetría que ordenó todo el diseño.** Los dos errores no cuestan lo mismo:

- decir *"no cuadra"* cuando cuadraba → alguien mira una orden de más
- decir *"cuadra"* cuando no cuadraba → **un cliente sin servicio, un ticket cerrado, y nadie se entera**

El segundo es invisible: una orden que cerró sola y no debía se ve igual que una que cerró bien. Por eso **todo** lo que sale mal —proveedor caído, respuesta fuera de formato, un lado vacío, la empresa sin el interruptor— devuelve `no_se_sabe`, **jamás** `si`.

**Se calcula una vez, no por pantalla.** Programación se refresca cada **15 segundos** y cada refresco llama a `revisar()`. Con el cotejo ahí dentro serían ~1.920 llamadas al modelo por orden y por día, multiplicado por cada supervisor con la pantalla abierta — una factura disparada por un camino que nadie mira, que es textualmente lo que le pasó a `vision`. Se calcula cuando el técnico manda su reporte, se guarda en `campo_cotejo_del_reporte`, y la revisión **lee**.

**Tercer interruptor, y apagado por defecto.** `TenantConfig.cotejo_reporte_campo` se separa de `vision_habilitada` y `vision_evidencias_campo` por el mismo argumento del 31/10: las otras dos mandan una **imagen** y esta manda **texto que escribió el personal de la empresa**. Una puede aceptarse sin la otra.

**Lo que los 10 módulos de conocimiento FTTH son, y lo que no.** El usuario pasó una especificación de 10 módulos (arquitectura FTTH, potencias ópticas, equipos, conectividad, fallas físicas, alarmas, tickets, imágenes, procedimientos NOC, analítica). **No son capacidades a construir: son el insumo de este juicio.** Sin saber de FTTH, el modelo acepta cualquier par de frases que suenen técnicas; con ese conocimiento sabe que si el ticket dice **LOS** y el técnico reporta *"estaba desenchufado"*, eso **sí cuadra** —desde la OLT una fibra cortada y un equipo sin luz se ven idénticos—. El carril para cargarlo ya existe y está decidido: `asistente.habilidades` y `corpus/<tenant>/`, no código (`SPEC/objetivos/entrenar-un-agente.md`).

Ficha y plan: [SPEC/objetivos/supervisor-noc-diagnostica-la-red.md](SPEC/objetivos/supervisor-noc-diagnostica-la-red.md).

### 8.24 DECISIÓN — La devolución que hace una persona cuenta igual que la del Supervisor (12/11/2026)

**El síntoma.** El usuario devolvió la OT #214 desde la pantalla, el técnico corrigió, los puntos quedaron en orden y **la orden no cerraba** — sin que nada dijera por qué. Hizo falta `por_que_no_cerro` para verlo:

```
4. filtro de la vuelta: LA DEJA AFUERA
   (vuelta=2, devuelta_por_el_supervisor=False, ticket_isp_ya_cerrado=False)
```

**No era un bug: era el diseño del 09/11 funcionando.** Una orden en vuelta > 1 entraba al cierre automático solo si la había devuelto **el Supervisor**, con este argumento escrito: *"si la devolvió una PERSONA, esa persona pudo cerrar el ticket a mano en WispHub, y ahí H4 sigue entero: no hay fila que leer"*.

**El hueco del argumento, y por qué se cambió.** Ese mismo riesgo existe en la **vuelta 1**, donde la orden **sí** cierra sola. El propio comentario lo admitía: *"el filtro por vuelta nunca protegió de ese caso"*. Una regla que protege en la vuelta 2 de un riesgo que acepta en la vuelta 1 no protege: confunde, y deja órdenes trabadas sin explicación.

**Lo que se decidió.** Si Dexter **registró** la devolución —da igual si la hizo el Supervisor o una persona en su pantalla— conoce la trayectoria entera y la orden entra al cierre.

**Lo que no cambió, y es lo que de verdad acota:** si Dexter ya cerró ese ticket alguna vez (`EVENTO_CERRADO` de `cierre_en_isp`), la orden sigue afuera. Ese cierre pudo reabrirse en el ISP y desde acá no se sabe. Esa condición se lee de la bitácora, nunca se supone.

Tres guardas lo fijan: la vuelta 2 **sin** registro de devolución sigue afuera, la devuelta por una persona entra, y la de ticket ya cerrado no. Revertir el cambio mata solo la del medio.

### 8.25 DECISIÓN — Mover una orden le QUITA el trabajo al técnico anterior, no solo se lo da al nuevo (14/11/2026)

**Lo que faltaba.** No había forma de mover una orden de un técnico a otro desde ninguna pantalla. El técnico que se enfermaba a media jornada se llevaba sus órdenes con él, y lo único que quedaba era esperar al reparto del día siguiente. El backend lo resolvía desde hacía meses (`AsignarTrabajoView`) y **ninguna pantalla lo llamaba** — un caso más de código construido que no corre (CLAUDE.md §6).

**Por qué el endpoint obvio era el equivocado.** `asignar()` pone al nuevo como responsable y le **deja la fila** en `asignaciones` al anterior. Para una cuadrilla eso está bien: quien deja de ser líder sigue en el equipo. Para mover un trabajo está mal, porque toda la autorización intra-tenant de campo mide pertenencia a `asignaciones`, **nunca** `es_principal` (`campo/views.py:88`, `campo/services/transiciones.py:140`).

Medido contra Postgres real el 14/11/2026, en la auditoría de frontera previa a integrar: después de «mover» la orden al técnico B, el técnico **A la marcó en camino, en sitio y la completó**. La bitácora quedó con `trabajo_completado_campo` a nombre de A sobre una orden cuyo responsable es B. Dos personas con escritura completa sobre el mismo trabajo, y el cierre atribuido a la equivocada.

**Lo que se decidió.** Mover es una operación propia (`/campo/trabajos/<id>/mover/`), no un alias de asignar: sube al nuevo y **borra la fila del anterior**, las dos cosas bajo la misma fila bloqueada. La guarda que lo fija no mira la tabla —eso sobreviviría a que mañana la autorización pase a mirar otra cosa— sino el efecto: el anterior podía marcar la orden antes del movimiento y **recibe 404 después**.

**Lo que no se mueve, y por qué.** Una orden ya **completada en campo** no se mueve. El trabajo lo hizo alguien, y la revisión del cierre, la devolución al ticket y la marca de agua de las fotos nombran al responsable: moverla se lo atribuye a quien no lo hizo. **En camino** y **en sitio** sí se mueven — ese es exactamente el caso que pidió el control.

**Lo que la pantalla no puede prometer.** `avisar_asignacion` sale solo si la persona es nueva en la orden (decisión propia, con su prueba desde antes). Devolverle la orden a quien la tenía, o dársela a quien ya figuraba de ayudante, **no manda ningún aviso**. La pantalla lo afirmaba igual; ahora lo pregunta: la respuesta trae `aviso`, y el mensaje dice lo que pasó.

**Y lo que decía que pasaba y no pasaba.** El texto avisaba que al anterior se le borraba la orden de la app *"con lo que tenga sin subir"*. Las dos mitades eran falsas en direcciones opuestas: con `asignar()` no se le borraba nada, y aunque se le borrara, `ordenTieneAlgoSinSubir` (`local_database.dart:3999`) **impide soltar una orden con la cola pendiente**. El texto alarmaba por una pérdida imposible y ocultaba el acceso que sí quedaba.

**El destino se valida en el servidor, con la regla que ya existía.** La pantalla solo ofrece a quienes salen ese día, pero esa lista vive en el navegador y `profile_id` es un campo de formulario: medido, el endpoint anterior aceptaba un perfil inactivo con 200, y la orden quedaba con un responsable que no la iba a ver nunca.

La primera versión exigió `PersonaDeCampo` activa **y falló en producción el mismo día**: se elegía un técnico del selector, se tocaba Mover y no pasaba nada. La regla con la que este sistema decide quién recibe una orden es `cuadrillas.destinatarios`, y dice *«el líder del día la recibe siempre, esté o no anotado entre los integrantes»*: entra por `jornada.lider`, que es un `Profile`, sin pasar por `PersonaDeCampo` en ninguna línea. Un líder no anotado como integrante no tiene esa fila — y el selector sí lo ofrece, porque sale de `destinatarios`.

**La lección, que vale más que el arreglo:** había dos reglas para la misma pregunta, en dos archivos — una decidía a quién **ofrecer** y la otra a quién **aceptar**. Validar en el servidor es correcto; inventar ahí una regla nueva en vez de usar la que ya decide, no. Ahora es `is_active`, la misma que `destinatarios` aplica al líder (`motivo = "lider_inactivo"`) y a cada integrante.

**Y la acción no tenía dónde reportar:** ningún bloque de la pantalla mostraba su resultado, así que el rechazo del servidor se veía como una recarga muda. Ninguna guarda vio las dos cosas: todas medían que el formulario se **dibujara**, no que **contestara**.

## 9. Despliegue

Un VPS gestionado con **Dokploy**: el motor, el CRM (backend, Celery, frontend) y un Supabase autoalojado del que se usa solo Postgres. **Pushear la rama de despliegue publica a producción** (autodeploy). El procedimiento, las variables, el webhook de WhatsApp y el diagnóstico de fallos viven en [DESPLIEGUE.md](DESPLIEGUE.md); las reglas de quién despliega y cómo se verifica, en CLAUDE.md §6–§8.

*Esta sección recomendaba un servidor on-premise con GPU para un modelo local. Dejó de aplicar en agosto, cuando el modelo pasó a DeepSeek (RNF-01).*

---

## 10. Riesgos y mitigaciones

| Riesgo | Mitigación |
|--------|-----------|
| Fuga de datos de clientes hacia el modelo | Listas blancas fail-closed + redacción del texto libre + guardia de salida, en código (§7.4) |
| Una empresa ve datos de otra | `app_backend` + empresa fijada en cada transacción: sin empresa, 0 filas. El backend Django todavía no falla cerrado (Ola 1, §8.17) |
| Una acción irreversible sale por error del modelo | Frontera de 8 pasos; las irreversibles solo por `frontera.critica()` con aprobación atada (§8.6) |
| **Una acción autónoma hace daño** | Lo crítico (cinco casos de §2) siempre pasa por una persona o por las cuatro condiciones de la autonomía ganada. Lo no crítico, por validación en código antes del efecto, verificación después, el interruptor que falla cerrado y los contrapesos de recontacto y satisfacción, que devuelven **esa** acción a aprobación si empeoran |
| **Se sube la resolución sin persona cerrando casos sin resolverlos** | Contrapesos obligatorios en el tablero: recontacto a 72 h y satisfacción (§2) |
| El modelo inventa datos | Siempre consultar herramienta; veredictos calculados en código; casos dorados sobre la traza |
| El modelo calcula mal un dato agregado | No calcula: compone la consulta y Python hace la cuenta (§12.5) |
| El modelo interpreta mal la pregunta y da un número exacto sobre el filtro equivocado | La respuesta declara siempre filtros y periodo usados (RF-15) |
| Incumplimiento normativo (Ley 1581) | Autorización de tratamiento que firma el cliente, que cubre a los proveedores de modelo y transcripción (RNF-01); baja respetada en todo aviso proactivo |
| El cliente no puede llegar a una persona | El pedido explícito lo detecta el código (`frases_pide_humano`), no el modelo |
| Caída de DeepSeek | Hoy sin respaldo (D6). Un segundo proveedor espera su autorización de tratamiento (RNF-04) |
| Un deploy publica con una guarda en rojo | CI sin Postgres y sin puerta del lado del servidor (D1, D2); va en paralelo a las olas (§8.17) |

---

## 11. Notas para el asistente de código (IDE)

Las reglas de trabajo viven en **CLAUDE.md**, que manda sobre este documento. Las tres que más se olvidan:

- **Nunca pedirle al modelo que calcule.** Conteos, sumas, promedios y comparaciones se resuelven en Python; el modelo compone los parámetros y redacta (§12.5).
- **Toda herramienta nueva necesita su lista blanca por rol**: sin ella devuelve nada (fail-closed). Si un campo es texto libre, va también a `campos_texto_libre`.
- **El objetivo es reemplazar la mano de obra humana lo más posible (§1, §8.18).** Una acción no crítica que pide aprobación es un pendiente, no una precaución. Quitarle la aprobación a una acción **crítica** (los cinco casos de §2) exige las cuatro condiciones, con su evidencia medida; nunca "porque el modelo ya lo hace bien". Y en ningún caso se quita la validación en código.

*Esta sección hablaba del prototipo `soporte_wisphub.py`, de `CAMPOS_PERMITIDOS` y de una ruta simulada: son de julio de 2026 y ya no describen el motor.*

---

## 12. Del asistente al cerebro — historia (julio 2026) y la decisión que sigue vigente

*§12.1–§12.4 son el análisis de julio de 2026 sobre el prototipo `soporte_wisphub.py`, y quedan como historia: los cambios que pedían ya están hechos (áreas, bucle de herramientas, sesión por usuario, aprobación en dos pasos, registro sin PII). **§12.5 sigue vigente** y es una regla del motor.*

Análisis del código de entonces (`soporte_wisphub.py`) frente al norte de aquel momento. **Nada hay que tirar.** El motor sobrevive; lo que cambia son firmas y dos supuestos estructurales.

### 12.1 Sobrevive sin tocar

- El patrón por herramienta: definición → validación → ejecución (simulada + real) → filtro. Es la unidad que se replica N veces.
- El filtro **fail-closed** y su normalización de formas de respuesta.
- La confirmación humana como concepto y `ACCIONES_SENSIBLES` como registro.
- Configuración por `.env` y el descarte del `thinking` del historial.

### 12.2 Cambios de firma (mecánicos)

| Hoy | Cerebro | Motivo |
|---|---|---|
| `filtrar_campos(nombre, datos)` | `filtrar_campos(nombre, datos, area)` | `CAMPOS_PERMITIDOS` pasa a `CAMPOS_POR_AREA` (§7.5): técnica ve IP, soporte no. |
| `HERRAMIENTAS` (constante) | `herramientas_de(area)` | Cada área ve solo su catálogo. |
| `SYSTEM` (constante) | `construir_system(area)` | El tono y las reglas cambian por rol. |

### 12.3 Cambios estructurales (los que cuestan)

1. **La confirmación está atada a la consola.** `requiere_confirmacion()` llama a `input()` y bloquea. En una interfaz web el flujo se parte en dos peticiones —proponer la acción, ejecutarla tras la aprobación—, lo que obliga a `responder()` a dejar de ser una función síncrona y pasar a manejar *estado* (una acción pendiente por sesión). Es el refactor más profundo del salto a web.
2. **`responder()` hace una sola ronda de herramientas.** Las preguntas de cerebro encadenan pasos ("buscá el cliente por cédula y *después*, con su ID, traeme sus facturas"). Hay que convertirlo en bucle con tope de iteraciones —el tope no es opcional: sin él, un modelo confundido puede llamar herramientas indefinidamente.
3. **El historial es una lista única, de un usuario, sin poda.** Multiusuario exige sesión por colaborador; conversaciones largas exigen ventana de contexto acotada.
4. **El filtro protege *qué* campos, no *cuántos* registros.** Una consulta agregada puede devolver miles de filas; volcarlas al contexto de un modelo de 4B lo desborda y degrada la respuesta. Resuelto por la decisión de §12.5.
5. **Trazas por `print()`** → logging estructurado para cumplir RF-13 (auditoría), sin volcar datos sensibles en texto plano. *Estado (16/09/2026, D20):* el camino de un turno ya no usa `print` — todo pasa por `nucleo/observabilidad/registro.py`, que no escribe teléfonos, wamids, textos de clientes ni el texto de las excepciones (ver ARQUITECTURA.md, "El log del motor no lleva datos de clientes"). También el reloj, la importación de tickets, el analista y el editor de configuración. Solo quedan `print` en tres módulos que no reciben datos de clientes (arranque del coordinador y del ejecutor, aviso del DBHOST), listados con su motivo en `tests/test_registro_sin_pii.py`, que además revisa que ninguno interpole una excepción ni una variable de PII.
6. **`ollama.chat` asume `localhost`.** Con el modelo en un servidor, pasa a `ollama.Client(host=...)` configurable por `.env`.
7. **Sin manejo de fallos del modelo.** Hoy, si Ollama está caído, el script revienta. Un servicio para varias áreas debe degradar con un mensaje claro.

### 12.4 Orden recomendado

Los puntos de §12.2 son prerrequisito de todo (son la Fase 2). La decisión de §12.5 hay que aplicarla **desde la primera** herramienta de agregación: define si el modelo ve datos o resúmenes, y rehacerla más tarde implica reescribir cada herramienta agregada, una por una.

---

### 12.5 DECISIÓN — Consultas agregadas: el modelo compone, el código calcula

**Decidido (28/07/2026).** Ante la pregunta "¿el modelo debe ver los datos o solo resúmenes?", se descartan las dos respuestas obvias:

- **Que vea las filas** — desborda el contexto y, sobre todo, lo pone a hacer aritmética. Un SLM se equivoca sumando con el mismo tono seguro con el que acierta.
- **Que solo reciba resúmenes precocinados** — seguro, pero solo responde las preguntas que alguien programó de antemano. Techo bajo: cada pregunta nueva del negocio exige una herramienta nueva. Eso es un tablero con chat, no el cerebro de §2.

**Se adopta la tercera vía: el modelo COMPONE la consulta, el código la CALCULA.**

El modelo traduce la pregunta a los *parámetros* de una herramienta de agregación parametrizada. No ve el dataset y no calcula nada:

```
"cuántos morosos hay en la zona norte este mes"
        │
        ▼  el modelo solo produce esto:
consultar_agregado(metrica="conteo", entidad="clientes",
                   filtros={"estado_pago": "moroso", "zona": "NORTE"},
                   periodo="2026-07")
        │
        ▼  Python filtra, agrupa y cuenta
{"total": 143}
        │
        ▼  el modelo redacta
"Clientes morosos en zona NORTE, julio 2026: 143."
```

Es la misma fortaleza que el modelo ya demostró (traducir intención a parámetros), aplicada al análisis. Con **una** herramienta parametrizada se cubren cientos de preguntas sin programar cada una.

**Reglas de implementación (obligatorias):**

1. **Todo número que lea el asesor tuvo que calcularlo Python.** Si el modelo tuvo que sumar para responder, el diseño está mal.
2. **Tope duro de filas hacia el modelo** (`LIMITE_FILAS`, hoy 50). Si el resultado es mayor: resumen + top-N + conteo total. Nunca la cola. Ver filas está permitido cuando las filas *son* la respuesta ("los 5 morosos con más deuda"), siempre acotadas y ordenadas por el código.
   - **Para contar no hace falta traer filas.** El paginado del API ya devuelve `count` con el total real: una consulta agregada pide `limit=1` y lee ese número. Contar 8.700 facturas es una sola llamada; que el modelo cuente 8.700 filas es imposible. *Verificado: `GET /api/facturas/?estado=1&limit=1` → `count: 3640` facturas pendientes.*
   - **Un total truncado es una respuesta incorrecta silenciosa.** Si se entregan menos filas que el total, el paquete debe declararlo (campo `aviso`) y el `total` debe ser siempre el `count` del API, nunca el número de filas traídas.
3. **Lista blanca de agregación**: qué campos se pueden filtrar, cuáles agrupar, qué métricas existen, qué rango máximo de periodo. Es el principio de siempre —el modelo propone, el código dispone— aplicado ahora a la *forma* de la consulta, no solo a sus argumentos.
4. **La respuesta debe declarar cómo se interpretó la pregunta.** Nunca *"hay 143"*; siempre *"Clientes morosos en zona NORTE, julio 2026: 143"*.

**Confirmación empírica de la regla 2 (julio 2026).** Al implementar `consultar_tickets_de_cliente` se le entregaron al modelo 50 tickets (~14.000 caracteres). Resultado: `qwen3:4b` **dejó de seguir el prompt** —respondió en inglés—, se puso a "analizar" la lista y concluyó que *"50 nuevas instalaciones están activas en la zona CORTE 15"*, una afirmación que nadie le pidió y que no se deduce del dato. Con el mismo caso reducido a conteo + desglose por estado + los 5 más recientes (1.283 caracteres), la respuesta volvió a ser correcta, en español y breve. No es una cuestión de eficiencia: **un modelo pequeño saturado de datos deja de obedecer las reglas de comportamiento**, y ahí el riesgo deja de ser la latencia y pasa a ser la exactitud.

**Por qué la regla 4 no es cosmética.** Esta decisión no elimina el error del modelo: lo traslada de la aritmética a la *interpretación*. El modelo ya no suma mal, pero puede componer un filtro equivocado —entender "zona norte" como `NORTE` cuando en WispHub se llama `ZONA 1`— y devolver un número impecablemente calculado sobre la pregunta incorrecta. Ese error es más peligroso que uno evidente, porque nadie lo nota. Declarar la interpretación permite que el asesor, que sí conoce los nombres reales, lo detecte de inmediato. Misma filosofía que el filtro fail-closed: no confiar, hacer visible.

### 8.26 DECISIÓN — La foto del daño frena el cierre, y se decidió NO arreglarlo (17/11/2026)

**El síntoma, y por qué parecía grande.** Una OT salió con siete puntos en verde y dos interrogantes, y uno era la foto obligatoria *«Daño encontrado»*. Esa foto existe para mostrar el elemento roto, y la regla 11 de [nucleo/canales/vision.py](nucleo/canales/vision.py) pide `ATENCION` al ver *«material deteriorado»*: la foto que documenta el problema es la que frena el cierre del arreglo. El arreglo parecía claro —una marca en la plantilla, como la que ya existe para `es_captura`— y costaba unas dos horas más el trabajo de marcarla en la plantilla de cada empresa.

**Se midió antes de construirlo** (CLAUDE.md §10), con `campo/management/commands/que_foto_frena.py`, sobre 60 días de producción:

```
Daño encontrado      24 de 41 miradas levantaron atención      59%
Medicion al salir    11 de 41                                  27%
test de velocidad    11 de 35                                  31%
Medicion al llegar    6 de 40                                  15%
```

El 59% confirmaba que es el requisito que más frena, por lejos. **Y la segunda medición dio vuelta la conclusión.**

**LA FOTO BUENA LEVANTA MUCHO MENOS ATENCIÓN QUE LA MALA, y es lo contrario de lo que se había previsto.** La hipótesis escrita antes de medir era que una foto nítida del daño levantaría *más* atención —el modelo ve mejor el deterioro— y que el sistema estaría premiando la foto borrosa. Medido:

```
                    muestra lo pedido        el resto
Daño encontrado         7/23   30%          17/18   94%
Medicion al salir       3/30   10%           8/11   73%
test de velocidad       6/29   21%            5/6   83%
Medicion al llegar      1/33    3%            5/7   71%
```

El patrón es el mismo en los cuatro requisitos. El sistema no premia la foto mala: marca la foto mala, que es lo que tiene que hacer.

**El número real del problema es 7, no 24.** De las 24 atenciones sobre la foto del daño, **17 son de fotos que no muestran lo pedido** —borrosas, o mostrando otra cosa— y ahí la atención es correcta. Solo **7** son el caso descrito: la foto está bien y frena por mostrar el daño. Siete en 60 días, uno cada nueve días.

**Lo que se decidió, y por qué.** **No se construye.** Dos motivos, y el segundo pesa más que el aritmético:

1. Siete casos en 60 días no pagan dos horas más el trabajo recurrente de marcar la plantilla de cada empresa que entre.
2. **El modelo devuelve un solo `ATENCION: si` y no dice por qué lo levantó.** Una marca que dijera «acá el deterioro no cuenta» apagaría también las 17 donde la foto no servía como evidencia. El arreglo no puede distinguir lo que el dato de entrada no distingue, y quedaría peor que hoy.

**Lo que la medición sí destapó, y queda abierto.** **18 de 41 fotos del daño (44%) no muestran lo pedido.** Ese es el problema grande, cuesta doble —frena la orden y deja al supervisor sin evidencia de qué se arregló— y no es del cierre: es de la app y de cómo se toma la foto. No se abrió en esta sesión.

**Para reabrir hace falta una medición nueva que mueva el 7** (CLAUDE.md §10). El comando que lo mide quedó en el repositorio, es de solo lectura y se corre con `python manage.py que_foto_frena --org <uuid>`.

**Una advertencia sobre ese comando.** Su línea *«en cuántas órdenes fue el único motivo»* mezcla los dos casos: cuenta una orden donde la foto del daño levantó atención *sin importar si la foto mostraba o no lo pedido*. Por eso dijo 21 donde el número relevante es 7. Además los cuatro requisitos suman 45 sobre 34 órdenes: hay solapamiento, y apagar un solo requisito no destraba todas las que lo nombran. Quien lo use para reabrir esta decisión tiene que leer la tabla de `MUESTRA`, no esa línea.

#### 8.26.1 REABIERTA el 20/11/2026 por decisión del usuario — el modelo no conocía el daño, y eso sí se arregla

**Qué dijo el usuario.** Que cada foto nueva del *«Daño encontrado»* que el modelo «no había visto» se rechaza, y que la idea es la contraria: que conozca su oficio, que si la foto es de telecomunicaciones la identifique, y que si está bien la pase.

**El error de la decisión anterior, que es mío.** El 17/11 se leyó que 18 de 41 fotos del daño (44%) *«no muestran lo pedido»* y se le atribuyó **al técnico y a la app** — sin mirar ni una de esas fotos. Era una inferencia escrita como hallazgo. Leída la instrucción con esa pregunta, el rechazo tenía **tres causas en el texto mismo**, y ninguna es del técnico:

| Regla | Qué decía | Qué le hacía a una foto del daño |
|---|---|---|
| 1 | Nombraba solo equipos de **adentro** de la casa: ONT, router, roseta, patch cord | Un cable partido en un poste, una caja NAP abierta o una acometida caída no estaban en su vocabulario |
| 9 | *«Si la foto no muestra equipos ni una instalación, decí que no se ve lo que se pedía»* | Un tendido roto no es ni un equipo ni una instalación: salía `MUESTRA: no`, que es lo que **devuelve la orden al técnico** |
| 11 | `ATENCION: si` ante *«material deteriorado»* | El deterioro es exactamente lo que esa foto tiene que mostrar |

Y el pie que acompaña la foto es solo *«Esta foto tenía que mostrar: Daño encontrado.»* — la plantilla base no trae instrucciones para ese requisito.

**Por qué el segundo motivo del 17/11 ya no aplica.** Se había descartado una marca en la plantilla porque *«el modelo devuelve un solo `ATENCION: si` y no dice por qué»*: apagarla en código apagaba también las fotos que no servían. Lo que se construyó no apaga nada en código: **es el modelo el que distingue**, porque es el único que ve las dos cosas a la vez — qué se pidió y qué hay en la imagen. Y no hay nada que marcar por empresa: la regla dispara con lo que el pie ya dice, se llame el requisito «Daño encontrado», «Falla» o «Avería».

**Qué cambió** en `INSTRUCCION_EVIDENCIA` ([nucleo/canales/vision.py](nucleo/canales/vision.py)):

- **Regla 1** — suma la red de afuera: acometida, caja NAP, empalme, splitter, poste, herrajes, tensores, tendido.
- **Regla 7b, nueva** — cuando lo pedido es un daño, una falla o una avería, lo roto **es** la foto correcta. Vale cualquier daño sobre telecomunicaciones *aunque sea de un tipo que no esté en la lista*, y vale la falla que no se nota por fuera (un equipo apagado, una luz roja).
- **Regla 9** — «no se ve lo que se pedía» queda para la foto que no muestra equipos, cables **ni red**, adentro o afuera.
- **Regla 11** — excepción: el daño pedido no levanta atención. La sigue levantando la foto que no sirve como evidencia.
- **Regla 12** — en la foto del daño, `MUESTRA: no` queda solo para la imagen que no tiene nada de telecomunicaciones.

**Lo que se afloja, dicho de frente.** Con esto, una foto de *cualquier* elemento de telecomunicaciones pasa como «Daño encontrado», se vea roto o no. Es deliberado —hay fallas que no se ven— y el costo es acotado: es la foto del *antes*, no la que prueba el arreglo; las mediciones y el reporte siguen teniendo sus propios puntos en la revisión.

**VERIFICADO:** el texto llega al modelo (la sección F de `tests/test_vision_evidencia_campo.py` afirma que el `system` que sale es esta constante), siete guardas nuevas (sección I) y **8 mutaciones muertas**. `test_vision_propositos.py` sigue en verde: ninguna palabra del detector de respaldo quedó en la parte descriptiva.

**NO VERIFICADO: que el modelo cumpla.** Es un cambio de prompt, o sea guía y no garantía (§7.4), y no hay fotos de daño fuera de producción con las que medirlo antes de desplegar. Se mide después, con lo que ya existe: `comparar_calidad_vision --evidencia <uuid> --solo-una` sobre una foto que hoy esté rechazada, y `que_foto_frena` otra vez en dos semanas. **Los números a mover: el 44% de «no muestra lo pedido» y el 30% de atención sobre fotos buenas.** Si no bajan, la causa no era esta.

### 8.27 El supervisor devuelve al técnico una orden que él detuvo (20/11/2026)

**El caso.** OT #328, instalación nueva: el técnico reportó un bloqueo y la orden quedó días sin salida. El usuario: *«no deja continuar y no deja devolver ni al técnico volver a iniciar»*, y pidió que el supervisor pueda devolverla **aclarando el bloqueo, con el contexto escrito por un humano**.

**Por qué no tenía salida — tres cosas a la vez, ninguna un error aislado:**

| Dónde | Qué pasaba |
|---|---|
| La app | No ofrece ninguna acción sobre una orden bloqueada. Es a propósito (`pasos_orden.dart`: se destraba desde la oficina) y **no se cambió** |
| La tarjeta de Programación | No mostraba el bloqueo: la barra dibuja `bloqueada` en el casillero de «En sitio», sin quién la paró ni por qué |
| El botón que destraba | Existía, pero solo en `/supervisor-noc/planes-semanales`. «Devolver» en Programación aplica solo a lo ya completado |

El backend ya lo resolvía entero (`campo/services/bloqueos.py::resolver`) y desde la pantalla donde el supervisor trabaja nadie lo llamaba: *código construido no es código que corre* (CLAUDE.md §6). Y destrabar **no le avisaba a nadie**.

**Qué se construyó.**

- `dia_publicado` manda `bloqueo` en la fila de la orden —quién, desde cuándo, categoría, motivo, qué necesita— solo cuando hay uno **abierto que detuvo el trabajo**.
- La tarjeta lo muestra y ofrece **«Devolver al técnico»**, con la aclaración obligatoria en las dos capas.
- La orden vuelve **al estado desde el que se bloqueó**, que guardó la fila del bloqueo al abrirse. Desde la pantalla no se elige destino.
- `resolver` le avisa a la cuadrilla (`avisos.avisar_destrabe`), por **cualquier** camino que destrabe, no solo este botón.

**Decisiones, con su motivo.**

- **El aviso va solo al teléfono, no al chat de la empresa**, y pasa por `sin_identificadores`: la aclaración es texto libre de una persona y sale del sistema hacia un push. Mismo criterio que el motivo de `mover_la_orden` (14/11/2026).
- **No se le avisa a quien destrabó**, ni por un bloqueo que se anotó sin detener el trabajo: en ninguno de los dos casos alguien quedó esperando.
- **La pantalla pregunta si el aviso salió** en vez de afirmarlo: una orden sin nadie asignado se destraba igual y no le llega a nadie.
- **La app no se tocó.** La versión instalada muestra el aviso como notificación del teléfono, con el texto completo; en su lista interna de avisos el verbo `trabajo_destrabado` sale con el nombre de la orden hasta que una versión nueva lo traduzca.

**VERIFICADO:** 9 pruebas nuevas de backend contra PostgreSQL y 11 de frontend; 10 mutaciones de backend y 8 de frontend, todas muertas (una de frontend sobrevivió a la primera versión de las pruebas y por eso existe la guarda «bloqueada pero sin bloqueo abierto»).

**Queda abierto, visto en la misma orden y no tocado:** el Supervisor le siguió mandando el recordatorio de «reportar» cada 15 minutos a una orden que estaba detenida.

### 8.28 DECISIÓN — Una captura de pantalla no frena la orden por ser captura (20/11/2026)

**El pedido.** El usuario: *«el supervisor no puede detener una orden solo por ser captura»*.

**Qué pasaba.** La instrucción con la que el Supervisor mira una evidencia no decía nada sobre capturas, salvo en la regla del catálogo. Solo la evidencia que la plantilla declara `es_captura` recibía el aviso de que una captura es legítima (07/11 y 08/11/2026). En las demás, el modelo veía una pantalla y podía escribir `ATENCION: si` —veredicto en REVISAR— o `MUESTRA: no` —la orden vuelve al técnico—. Las dos frenan.

**Qué cambia.** En `INSTRUCCION_EVIDENCIA`, reglas 11 y 12: una captura se nombra como tal y se juzga **por lo que muestra**, igual que cualquier foto. Frena solo si lo que muestra no sirve como evidencia de lo pedido.

**Qué NO cambia.**

- La **foto tomada de otra pantalla** sigue como la dejó la decisión del 07/11: el pedido de hoy nombra la captura, no esa.
- Una captura que muestra **otra cosa** que lo pedido sigue siendo `MUESTRA: no` (el caso del 05/11: una captura del sistema de tickets donde iba el equipo).
- No se toca código de decisión: es el modelo el que ve la imagen. Guía, no garantía (§7.4).

**Lo que se pierde, dicho antes de que cueste.** Una foto vieja o ajena reenviada como captura ya no se distingue por el formato. Si eso aparece en producción, la respuesta no es volver a frenar todas las capturas: es que la plantilla marque en qué evidencias no se aceptan.

**VERIFICADO:** 4 guardas nuevas (`tests/test_vision_evidencia_campo.py`, sección J) y sus mutaciones muertas; miden que la regla **llega** al modelo.
**NO VERIFICADO:** que el modelo la obedezca. `cli/evaluar.py` no recorre este camino y fuera de producción no hay capturas reales de técnicos. Se mide después del despliegue con una orden de prueba.

#### 8.28.1 La primera prueba volvió devuelta: la regla se dice junto a la imagen (20/11/2026, OT #281)

**El caso.** Con 8.28 ya desplegado, el usuario adjuntó una captura en lugar de una foto en la OT #281 y la orden volvió al técnico igual: *«aún así me la devolvió»*.

**Lo que NO se pudo medir, y se dice primero.** No hubo forma de leer la bitácora de la #281 (`por_que_no_cerro` se corre dentro del contenedor de producción). Cuatro reglas devuelven una orden solas: `MUESTRA: no`, `CATALOGO: si`, el número de la foto que no coincide con el escrito, y la medida fuera de rango. **Cuál disparó es INFERIDO, no verificado.**

**Qué se cambió, y por qué ahí.** La regla de 8.28 vivía en una instrucción general de trece reglas, donde compite con la regla 12 («'no' es para lo que muestra algo DISTINTO»). Lo único que ya había funcionado con capturas es el **pie que viaja pegado a la imagen** (el del test de velocidad, 07 y 08/11). Ahora ese pie también lo recibe toda imagen que la app marca `de_galeria`: una captura solo puede entrar por la galería, así que el dato es duro y no una sospecha del modelo. A la foto de cámara no se le dice nada.

**Qué no se afloja.** Una imagen de galería que muestra otra cosa, o que no se distingue, se sigue marcando. Las otras tres reglas no se tocan: una captura de un medidor cuyo número no coincide con el que escribió el técnico **sigue volviendo**, y no por ser captura.

**VERIFICADO:** 5 pruebas nuevas contra PostgreSQL (`campo/tests/test_la_captura_se_le_dice_al_modelo.py`) y sus mutaciones muertas; miden que el texto **llega** junto a la imagen.
**NO VERIFICADO:** que esta fuera la causa en la #281, y que el modelo obedezca. Si la próxima prueba vuelve devuelta, el motivo está escrito en la devolución que recibe el técnico en la app: con eso se sabe cuál de las cuatro reglas fue.

#### 8.28.2 Tercera vez devuelta: la garantía pasa al código, y la tarjeta dice por qué (21/11/2026)

**El caso.** Con 8.28 y 8.28.1 desplegados, el usuario: *«aún sigue devolviendo las órdenes que mandaron las evidencias por captura y no por foto»*.

**El error, que es mío y es de método.** Dos arreglos seguidos fueron **texto para el modelo**, desplegados sin poder medir si el modelo obedecía (`cli/evaluar.py` no recorre este camino). Es lo que CLAUDE.md §4 prohíbe: *el prompt es guía, el código es la garantía*. Y debajo había un segundo hueco: la tarjeta de una orden devuelta decía «Corrección requerida» y nada más, así que nadie podía decir **cuál** regla la devolvía. Se arreglaba a ciegas.

**Qué cambia — dos cosas.**

| | Antes | Ahora |
|---|---|---|
| Imagen elegida de la galería que el modelo dice que «muestra otra cosa» | Volvía sola al técnico | Queda en duda y la mira una persona |
| Imagen de galería del medidor en la que el modelo no lee ningún número | Volvía sola al técnico | Queda en duda y la mira una persona |
| Tarjeta de una orden devuelta | «Corrección requerida» | Quién la devolvió, cuándo, qué tiene que rehacer y el motivo |

La app marca `de_galeria` desde el 09/11 y una captura de pantalla solo puede entrar por ahí: el dato es duro. Es la regla del 31/10 —*una opinión no verificada de un modelo no puede frenar el trabajo de un técnico*— aplicada donde el modelo más se equivoca.

**Qué sigue devolviendo, sea de galería o no**, porque no es una opinión sobre la imagen: lo que falta en el checklist, la medida fuera de rango, el número leído de la foto que no coincide con el que escribió el técnico, y la imagen de catálogo (toda imagen de tienda entra por la galería: eximirla habría apagado esa regla entera).

**Lo que se pierde.** Una imagen equivocada elegida de la galería ya no vuelve sola: espera a una persona. No cierra sola —el veredicto queda en «hay dudas»—, pero cuesta un clic, y un técnico que elija siempre de la galería se saltea la devolución automática. Si eso aparece, el número a mirar es cuántas órdenes en «hay dudas» traen una imagen de galería.

**VERIFICADO:** pruebas nuevas contra PostgreSQL de las dos reglas (con su control: la misma imagen tomada con la cámara sí devuelve) y de la tarjeta, con sus mutaciones muertas.
**NO VERIFICADO:** cuál regla devolvía las órdenes del usuario. Si después de este despliegue una orden con captura vuelve devuelta, la tarjeta ya lo dice.


#### 8.28.3 La tarjeta mostró la regla: era «imagen de producto» (21/11/2026, OT #284)

**MEDIDO, por primera vez.** Con 8.28.2 desplegado, la tarjeta de la OT #284 dijo por qué volvió: *«Tiene que rehacer: Medicion al salir — Revisá las fotos: 1 es una imagen de producto, no una foto del trabajo»*. La captura del medidor se tomó por material de catálogo (`CATALOGO: si`).

**Era la única regla que 8.28.2 dejó afuera**, con un razonamiento que parecía bueno y resultó ser el que fallaba: *«toda imagen de tienda entra por la galería: eximirla habría apagado esa regla entera»*. Tres despliegues apuntaron a otras reglas; el cuarto la dejó viva a propósito. Lo que la encontró no fue leer más código sino **hacer visible el motivo**.

**Qué cambia.** Una imagen elegida de la galería que el modelo toma por catálogo ya no devuelve la orden sola: queda en duda, con su texto, para una persona.

**Lo que se pierde, y es más que antes.** La regla del 09/11 (*la foto bajada de una tienda vuelve sola*) queda en la práctica apagada para la devolución automática, porque esas imágenes entran por la galería. Una persona la sigue viendo marcada —«es una imagen de producto»— y decide. Se elige eso sobre devolverle a un técnico un trabajo bien hecho: el modelo no separa una captura de una imagen de producto, y la regla 13 de la instrucción, que se lo pide, no alcanzó.

**Lo que sigue devolviendo, sea de galería o no:** lo que falta en el checklist, la medida fuera de rango y el número leído que no coincide con el escrito.

**VERIFICADO:** 5 pruebas nuevas contra PostgreSQL, con su control (la misma imagen tomada con la cámara sí devuelve) y el caso de la #284 entero.
**Queda abierto, visto en la misma tarjeta:** el motivo de la devolución arrastra frases que el técnico no puede corregir (*«No se pudo comparar el reporte con el ticket»*). No se tocó.

### 8.29 DECISIÓN — El listado que baja la app ya no trae la historia entera (21/11/2026)

**El reclamo.** El usuario: *«la app demora mucho en sincronizar y eso que tiene conexión wifi (…) sale siempre sincronizando (…) a las horas es que sincronizan»*.

**Lo que se leyó en el código — VERIFICADO leyendo, NO medido en un teléfono.**

| Dónde | Qué hace |
|---|---|
| `sync_queue_service.dart::_descargarOrdenesAsignadas` | Baja el listado y **por cada orden** pide su detalle, una detrás de otra |
| `_unaPasada` | Hace esa descarga **dos veces** por pasada, y lo que el técnico escribió no empieza a subir hasta que la primera termina |
| `TrabajosListView` (servidor) | Devolvía **todo** lo que el técnico tuvo asignado alguna vez, en cualquier estado |

El costo de una pasada crecía con la antigüedad del técnico y no con su trabajo del día. Con 200 órdenes en la historia son más de 400 pedidos por pasada; la pasada dura más que los 2 minutos del reloj que dispara la siguiente, y de ahí «siempre sincronizando».

**Qué se cambió.** El listado deja afuera lo **cerrado o cancelado hace más de 3 días** (`DIAS_DE_TERMINADAS_EN_EL_LISTADO`, medido con `updated_at`). Lo que sigue abierto no vence nunca. Quien pide un `estado` o `historia=completa` lo recibe entero. El detalle de una orden vieja se sigue pudiendo abrir.

**Por qué en el servidor y no en la app.** Llega hoy a los teléfonos ya instalados: la app suelta sola lo que el servidor deja de listarle y protege lo que tenga algo sin subir. El único consumidor de este listado es la app (medido: la web no lo llama).

**Lo que NO arregla, y queda abierto.**

- La app sigue pidiendo el detalle de cada orden **abierta** dos veces por pasada, y sigue bajando antes de subir. Eso se arregla en la app y exige instalar una versión nueva.
- Una cuenta con rol de gestión que use la app recibe las órdenes de **toda** la empresa, no solo las suyas.
- «N cambios necesitan que alguien los revise» es otra cosa: cambios que el servidor **rechazó**. No se midió por qué; el motivo está escrito en la hoja de pendientes de la app.

**VERIFICADO:** 13 pruebas nuevas contra PostgreSQL y 8 mutaciones muertas.
**NO VERIFICADO:** cuántas órdenes baja hoy cada teléfono, ni cuánto tarda una pasada antes y después. El número a medir: segundos de una pasada completa en el teléfono de un técnico con más de un mes de trabajo.

### 8.30 DECISIÓN — El Supervisor mira de dónde salió una imagen de galería y de cuándo es (21/11/2026)

**El pedido.** El usuario: *«cuando él verifica una imagen, ¿mira la hora y el origen?»* — no lo hacía — y después: *«que revise la fecha en que es la captura y si es de internet o captura del teléfono»*.

**Qué había.** De una imagen elegida de la galería se sabía una sola cosa: que venía de la galería. La hora que viajaba era la del momento en que el técnico la **eligió**. Lo único que separaba una captura de hoy de una imagen de tienda era la opinión de un modelo, que el mismo día se vio fallar (8.28.3).

**Qué se construyó — sin modelo, en código.**

| Dónde | Qué |
|---|---|
| App (`origen_de_la_imagen.dart`) | Al elegir de la galería lee de la cabecera del archivo: su tamaño en pixeles, si el nombre dice «captura», la fecha que trae el nombre, y la fecha y la cámara que trae adentro (EXIF). Manda además el tamaño de la pantalla del teléfono. **No manda el nombre del archivo.** |
| Servidor (`campo/origen_de_la_imagen.py`) | Clasifica: *captura de este teléfono* (mide exactamente lo que la pantalla), *captura* (lo dice el nombre), *foto guardada* (trae cámara) u *origen desconocido*. Compara la fecha con el día en que se adjuntó |
| Revisión del cierre | Un décimo punto, `origen`, y una línea al lado de cada imagen |

**Las reglas, con su motivo.**

- **Nunca devuelve una orden ni niega un cierre.** Vale `True` o `None`. Todo lo declara el teléfono, que el técnico controla: sirve para ver un descuido, no para probar un engaño (CLAUDE.md §10).
- **Solo la evidencia positiva levanta una duda:** la fecha se leyó y es de otro día, o la app miró y la imagen no es captura ni foto de cámara. «No se pudo saber de cuándo es» **no** es una duda: cómo nombra cada marca sus capturas no está medido, y tratar lo ilegible como sospechoso marcaría todas las capturas de una marca que nombra distinto.
- **No dice «es de internet».** No se puede probar; se dice lo que no es.
- **La fecha se compara contra el día en que se adjuntó**, no contra la visita: las dos salen del mismo reloj —el del teléfono—, así que la comparación no depende de que ese reloj esté en hora.
- **Una app vieja no levanta dudas:** sin `origen_version` nadie miró, y eso no es «origen desconocido».
- **La opinión del modelo sigue aparte.** Este punto no tapa un «es una imagen de producto»: una captura de pantalla de la página de una tienda es una captura de este teléfono, de hoy.

**VERIFICADO:** pruebas de la app (cabeceras PNG y JPEG armadas byte a byte, nombres de cuatro marcas), del servidor contra PostgreSQL y de la tarjeta, con sus mutaciones.
**NO VERIFICADO, y es lo primero que hay que medir:** en un teléfono real, que el tamaño de una captura coincida con el que la app lee de la pantalla, y que el nombre del archivo llegue con la palabra y la fecha. Si no coinciden, la tarjeta lo muestra: una captura legítima saldría como «origen desconocido» con las dos medidas escritas.
**Exige instalar una versión nueva de la app.** Hasta entonces el servidor no recibe estos datos y el punto no aparece.

**MEDIDO EN UN TELÉFONO REAL (21/11/2026, OT #283, app 1.0.19).** Cuatro capturas adjuntadas desde la galería: las cuatro salieron como *«Captura de pantalla de este teléfono»* — el tamaño que la app lee de la pantalla **sí** coincide con el de sus capturas en ese modelo. Las cuatro dijeron también *«el archivo no dice de cuándo es»*: en ese teléfono la fecha no llega en el nombre en una forma conocida. No levanta una duda (es la regla de arriba), pero queda sin medir **cómo** nombra ese modelo sus capturas — falta anotar marca y modelo y un nombre de archivo de ejemplo.

### 8.31 DECISIÓN — La nota al ISP sale después de contestarle al técnico, y «en curso» ya no traba el cambio (21/11/2026)

**El error que lo originó.** El usuario: *«demoran en llegar los reportes del técnico que manda por app»*, y en el teléfono *«10 cambios necesitan que alguien los revise»*.

**La causa, leída en el código (no medida en producción: ese día no había cómo).**

| Qué | Dónde | Número |
|---|---|---|
| Marcar «en camino», «llegada» y mandar el reporte le escribían al ISP **dentro** de la petición del técnico | `campo/views.py` → `nota_al_isp._pedir` | espera hasta **45 s** |
| La app espera la respuesta | `api_client.dart` | **20 s** |
| El reintento de la app, con la misma clave, encontraba el primer intento todavía corriendo | `campo/services/idempotencia.py` | contestaba **409** |
| La app trata un 409 como conflicto y no lo reintenta más | `sync_queue_service.dart` | el cambio quedaba «para revisar» **estando aplicado** |

Es además lo que CLAUDE.md §12 prohíbe: esperar una operación externa con el técnico en la calle. `revisar_el_cierre_ya` y `analizar_evidencia` ya habían salido de la petición por lo mismo; estas dos notas habían quedado adentro.

**Qué se decidió.**

1. **La petición solo deja pedida la nota** (`campo.tasks.pedir_nota_al_isp`); la escribe una tarea de Celery, `anotar_en_el_isp`, después del commit. La nota al ticket de Dexter y las fotos adjuntas siguen dentro de la petición: son locales.
2. **El orden no se pierde.** Dentro de la petición las notas salían de a una; un worker corre varias tareas a la vez, y un teléfono que estuvo sin señal manda las tres en el mismo segundo. Cada nota pedida deja una marca en la caché compartida hasta que su tarea termina, y una tarea no escribe mientras haya una marca de un momento anterior de la misma orden. **El cierre automático espera igual**: cada nota deja el ticket En Progreso, y una nota que llegara después del cierre lo reabriría.
3. **Nada espera para siempre.** Cada tarea se reprograma como mucho 60 veces (180 s, por encima de la cadena más larga que puede tener adelante: tres notas de 45 s) y después sale igual. La marca dura 900 s si nadie la suelta —solo cuenta para una tarea que se perdió—. Si la caché no contesta, las notas salen sin esperarse: pueden quedar desordenadas.
4. **Lo que llega tarde no se escribe**: si la orden ya cerró, se canceló, va por otra vuelta, **o el ticket del ISP ya se cerró aunque la orden siga abierta**, la nota no sale y queda en la bitácora como `llego_tarde`.
5. **«En curso» es «volvé en un rato»**: 429 con `Retry-After: 5`, que la app instalada ya sabe reintentar — **no hace falta una versión nueva de la app**. Una clave que lleva `procesando` más de 180 s sigue siendo 409: el proceso que la creó murió, nadie va a completarla, y eso sí es para una persona.

**Lo que NO promete.** Sin broker la nota no sale (queda `sin_cola` en la bitácora); no se hace dentro de la petición como respaldo, porque sería volver a esperar al ISP justo cuando algo ya anda mal. Y los cambios que **ya** quedaron «para revisar» en un teléfono no se destraban solos: hay que reenviarlos desde la app.

**No se tocó, y sigue pendiente del mismo diagnóstico:** la pestaña de Programación recalcula la revisión de **todas** las órdenes por revisar en cada refresco de 15 s, por cada pestaña abierta. Es la otra mitad de la lentitud y compite por los mismos hilos del servidor. **Resuelto en §8.33.**

**Lo que encontró la auditoría independiente antes de integrar, y quedó corregido (21/11/2026).**

| Hallazgo | Cómo se midió | Qué se hizo |
|---|---|---|
| En un worker real la tarea esperaba 9 s y **moría** sin escribir la nota ni dejar rastro: `self.retry(max_retries=None)` no es «sin tope», es «usá el de la tarea», que es 3 | Worker de Celery 5.6.3 con broker en memoria: corrió 4 veces y terminó en `MaxRetriesExceededError`. Las pruebas no lo veían porque llamaban la tarea como función | `max_retries=None` en el decorador; pruebas nuevas por `.apply()`, que recorre el camino del worker |
| La marca vencía a los 120 s mientras la tarea todavía esperaba en la cola | Deducido leyendo | La vida de la marca (900 s) se separó del tope de espera (180 s) |
| Aprobar a mano y el ciclo de cada hora cierran el ticket sin mirar las marcas, con la orden todavía en `completada_campo` | Leído en `despacho_views.py` y `cierre_por_el_supervisor.py` | La tarea mira el evento `ticket_isp_cerrado`, no solo el estado de la orden |

**Límites que quedan, a propósito.** Si el worker muere con una nota a medio escribir (un despliegue), esa nota se pierde sin rastro: nadie la reintenta. Durante un despliegue, un backend nuevo puede pedir una nota que el worker viejo todavía no conoce, y el mensaje se descarta. Y una persona que aprueba en el mismo segundo en que el reporte se está escribiendo puede ganarle. `CAMPO_NOTA_AL_ISP` no está declarada en ningún servicio del compose: ponerla en Dokploy no llega a ningún contenedor (ya era así).

**VERIFICADO:** `campo/tests/test_la_nota_al_isp_sale_despues.py` y `test_idempotencia_api.py` contra PostgreSQL (32 casos), con 18 mutaciones; y por el auditor, leyendo `docker-compose.prod.yml`, que el worker de producción tiene las variables del motor, el mismo Redis de caché y el mismo volumen de fotos que el backend. **NO VERIFICADO:** el tiempo real en producción antes y después —la primera medición es mirar si «en camino» contesta en menos de un segundo con el ISP lento—, cuánto tarda en producción la nota del reporte con sus fotos, y el aislamiento por empresa de la tarea contra una base con las políticas reales (se apoya en que `revisar_el_cierre_ya` usa el mismo patrón y ya corre).

### 8.32 DECISIÓN — De una foto con un problema se lee el por qué en un renglón (21/11/2026)

**El pedido.** El usuario, con la OT #283 en la pantalla: *«el texto que describe es muy largo»*. El 17/11 ya había pedido *«que mejor muestre si pasa, y cuando no pase, por qué»*, y quedó a medias: la foto sin problemas se resumió en una línea, pero la que tenía un problema **abría sola** su detalle — la instrucción entera de la plantilla (escrita para el modelo), la prosa entera y las tres marcas del protocolo tal cual: *«CATALOGO: no MUESTRA: si ATENCION: si»*.

**Qué cambia.** Sin tocar nada se lee una frase: la conclusión del modelo, sin las marcas, hasta 110 caracteres y cortada donde termina una frase (`texto-de-la-foto.js`). El detalle entero sigue a un clic y ya no se abre solo. Ningún dato nuevo y ninguna decisión nueva: qué foto pasa lo sigue diciendo `estado-de-la-foto.js`.

**Lo que ese mismo caso mostró sobre las capturas, y no se cambió.** De las cuatro capturas de la #283, dos pasaron sin observaciones. Las dos que pidieron una mirada no fue por ser capturas (§8.28) ni por su origen (§8.30, que quedó en ✓): el modelo vio **una imagen de catálogo del medidor**, sobre fondo blanco, donde se pedía una medición. Es la regla del catálogo, que sigue en pie; cambiarla es otra decisión.

### 8.33 DECISIÓN — Programación no recalcula la revisión del cierre si nada cambió (21–22/11/2026)

**El error que lo originó.** El usuario: *«la pestaña de Supervisor cuando se recarga demora en salir»*. Es la otra mitad del diagnóstico de §8.31, que había quedado anotada sin tocar.

**Lo que se midió** (PostgreSQL real, órdenes de prueba **sin fotos**: es un piso, una orden real lee más).

| Qué | Antes | Después |
|---|---|---|
| Un pedido con 10 órdenes viejas por revisar + 5 del día | **339** consultas | **50** en el pedido repetido |
| De esas, dentro de `revisar()` | 275 | 0 |
| Llamadas a `revisar()` para 15 órdenes | **20** (las del día, dos veces: una para las cuentas y otra para la tarjeta) | 15 en frío, 0 repetido |
| Consultas que agrega cada orden por revisar | ~15 | 0 (la huella son 6 para todas) |
| Al **cargar** la pantalla, cuántas veces se revisaba cada orden | hasta **4**: el material del día armaba el día publicado entero, en paralelo, para leer la prioridad de cada orden | **1** en frío, 0 si alguien la miró en el último minuto |
| Viajes al backend en fila al cargar | la marca de agua y el contrato, uno detrás del otro, **después** de los otros cuatro | los seis a la vez |

El pedido de la primera fila se repite cada 15 s por cada pestaña a la vista.

**Qué se decidió.**

1. **Una huella por orden, antes de calcular** (`campo/revision_sin_repetir.py`): cuántas filas tiene y cuándo se tocó la última en cada tabla que la revisión lee —eventos, fotos, análisis, material, cotejo con el ticket—; lo que lee de la orden misma y de su plantilla, **por su valor** (no por la fecha de la fila, que un `.update()` no mueve); un sello de las mediciones después del arreglo; si la orden espera esa medición; la zona de la empresa; y el código desplegado. Si la huella es la de la última vez, se devuelve la revisión de entonces.
2. **No contradice «se calcula, no se guarda»** (`revision_del_cierre.py`). Aquella decisión existe porque la medición llega después del cierre y un veredicto guardado diría «revisar» cuando ya se sabe. Por eso la medición **entra en la huella**: cuando llega, se recalcula en el pedido siguiente. No se guarda una decisión; se evita repetir una cuenta cuyo resultado no pudo cambiar.
3. **Solo para mostrar.** Quien cierra —una persona al aprobar (`despacho_views.py`), o el Supervisor por su puerta (`cierre_por_el_supervisor.py`)— llama a `revisar()` directo, y el serializer de la aprobación no recibe ningún veredicto de la pantalla.
4. **Un minuto como red de atrás.** Lo que la huella no ve —una fila escrita con `bulk_update`, dos escritores que confirman cruzados— no queda viejo más de 60 s.
5. **Si algo falla, se calcula.** Caché caída, huella que no sale o revisión que revienta: la pantalla sale por el camino de siempre. Una revisión que falló no se guarda. Con la caché caída no se intenta además guardar: cada intento espera su tope y sería pagarlo dos veces. Si falla **todo**, cada tarjeta lo dice en vez de quedar sin botones.
6. **Una sola perilla de operación:** `CAMPO_REVISION_VIDA_SEGUNDOS` (60 por defecto, tope 600; `0` vuelve a calcular siempre). No es configuración de una empresa: es si el atajo está puesto y cuánto se le confía. **Está declarada en el servicio `backend` del compose de producción**, con guarda (`tests/test_perilla_de_la_revision_declarada.py`).
7. **El material del día ya no pide la revisión** (`del_dia(..., con_revision=False)`): de cada orden lee el estado y la prioridad.

**Un defecto que apareció al pasar, y quedó corregido.** En `del_dia`, el diccionario de «por qué se devolvió» (21/11) se llamaba `ultimo`, igual que el de «quién la asignó», y lo pisaba: con **una** orden devuelta en la pantalla, todas las demás decían «sin registro» y las cuentas «por el Supervisor / por personas» salían mal.

**La lección de método que dejó.** La primera versión no ahorraba nada y todas las pruebas de Programación estaban en verde: la huella reventaba por un nombre de campo mal escrito y el código caía, callado, a calcular siempre —que es exactamente lo que el diseño pide cuando algo falla—. Solo se vio al **medir** el segundo pedido (339 contra 339). Un respaldo silencioso necesita una prueba que cuente si el camino rápido se toma; «devuelve lo correcto» no distingue un atajo que funciona de uno que nunca se usa. Y pasó una segunda vez el 22/11: al repetir sobre el código corregido las mutaciones que ya habían muerto, **una sobrevivió** —quitarle la empresa a la clave—. La prueba armaba la huella por su cuenta para plantar una entrada ajena; al sumarle a la huella la zona y el código, la suya dejó de coincidir con la real, la entrada plantada nunca valía y la prueba pasaba sola. Ahora copia la huella de lo que quedó guardado. Las mutaciones se repiten después de cada corrección, no una vez.

**Lo que encontró la auditoría independiente antes de integrar (22/11/2026), sin bloqueantes.**

| Hallazgo | Cómo se midió | Qué se hizo |
|---|---|---|
| El interruptor no se podía accionar en producción: el backend recibe una lista explícita de variables y la nueva no estaba | Leído en `docker-compose.prod.yml` | Declarada en el compose, con guarda en la raíz |
| El número medido era el del pedido repetido; **la recarga en frío seguía pagando casi todo, y dos veces**, porque el material del día armaba el día publicado entero en paralelo | Leído en `material_del_dia.py` y en la carga de la página | El material ya no revisa (punto 7) |
| Reemplazar todo lo que la huella toma de la orden por su id dejaba las 22 pruebas en verde | Mutación corrida por el auditor | Grupo F de pruebas: cada cambio con `.update()`, mirando el efecto en la tarjeta |
| Renombrar una plantilla, cambiar la zona de la empresa, `recalcular_atencion_fotos` y un despliegue que cambie el criterio no movían la huella | Leído | El nombre del tipo, la zona y el código entran en la huella; el comando mueve `updated_at` |
| Si fallaba toda la revisión, las tarjetas quedaban sin revisión y sin botones | Leído | Cada tarjeta muestra el error (punto 5) |
| Las pruebas solo recorrían la caché en memoria | El auditor corrió las 22 contra un Redis real con el `KEY_PREFIX` de producción: 22 pasaron | — |

**Qué cambia de dónde viven los datos.** La revisión guardada lleva lo que la tarjeta ya muestra —el resumen del ticket, lo que escribió el técnico, la prosa del análisis de cada foto— y pasa a estar en el Redis de la misma instalación (sin puertos publicados), con la clave por empresa y por orden. No sale a ningún tercero ni a ningún log. «60 s» es lo que vale en memoria; el volcado a disco de Redis puede retenerlo más.

**Límites que quedan, a propósito.**

- **La recarga en frío sigue revisando cada orden una vez.** Si nadie tuvo la pantalla a la vista en el último minuto (el sondeo se detiene con la pestaña oculta), la primera carga paga la cuenta entera. Subir la vida de lo guardado lo achica, y es una decisión que se toma con el número de producción a la vista: `python manage.py medir_programacion` lo imprime.
- **Cuando el Supervisor mide cualquier orden, se recalculan todas las de la pantalla** (el sello de mediciones es uno para todas). Durante su ciclo de cada hora el atajo ahorra menos. Inferido, no medido.
- Los recordatorios de cada orden se siguen leyendo desde la fecha de la orden más vieja de la pantalla; y las 40 consultas de base del pedido (cuadrillas, avisos, tiempos) quedaron igual.
- `despacho_views.py` guarda la foto de la revisión al aprobar llamando a `revisar(orden)` **sin** decirle qué órdenes esperan medición: esa foto puede diferir de la tarjeta en una orden que la espera. Ya era así; no se tocó.

**VERIFICADO:** `campo/tests/test_la_revision_no_se_repite.py` (41 casos) contra PostgreSQL real, con **45 mutaciones** en tres rondas, todas muertas, y las de la primera ronda repetidas sobre el código ya corregido; la suite completa de `campo/` más `operaciones/tests/test_el_supervisor_arma_la_jornada.py`: 2.613 pasan, y fallan las dos que ya fallaban en `origin` (`test_a4_cada_empresa_la_suya`, `test_n2_un_ticket_de_OTRA_empresa_no_se_toca`); `page-server.test.js` (35) con su mutación; y por el auditor, las pruebas de la primera versión contra un Redis real. **NO VERIFICADO:** ningún tiempo de producción —los números de arriba son consultas contra una base local con órdenes sin fotos—; cuánto tarda allá la recarga en frío, que es lo que decide si conviene subir la vida de lo guardado; y si durante el ciclo de cada hora del Supervisor el atajo ahorra algo. Lo mide `python manage.py medir_programacion`, corrido en el contenedor del backend.

### 8.34 DECISIÓN — La instalación se hace entera desde la app: contrato, IP, material y la ONU en la red (25–26/11/2026)

**El error que lo originó.** El objetivo del usuario: *«que la instalación sea lo más fácil posible para el técnico, y que crear el cliente en WispHub sea lo último»*. Dos pruebas suyas en el teléfono (la OT-12 el 25/11, y la 1.0.20 el 26/11) dejaron dos listas de arreglos: la cédula con «CC» dibujado adentro, las autorizaciones en la pantalla cuando ya vienen firmadas en la solicitud, la dirección escrita de diez formas («cll», «kra»), el corte que no dejaba escoger, el técnico eligiendo la IP a mano, «Ver contrato» y «Reportar» repetidos al final de cada paso, un campo de WiFi sin uso, una roseta que en Rapilink no existe, el material escrito de cero en cada orden, y la ONU que había que ir a autorizar aparte en SmartOLT. Y uno que no se veía: **la lista de IP libres de la app nunca pudo ofrecer ninguna**, porque la lectura de ocupación (`ocupacion_ip.py`, 14/11) no estaba conectada para Rapilink ni la disparaba ninguna pantalla (CLAUDE.md §6, *código construido no es código que corre*). El detalle pedido por pedido está en `SPEC/objetivos/agente-de-campo-para-instalaciones.md`.

**Lo que se midió antes de decidir** (todo de solo lectura).

| Qué | Resultado | Qué decidió |
|---|---|---|
| La primera palabra de la dirección de 5.190 clientes activos de WispHub | CALLE 1.672, CRA 1.560, CL 205, CR 200, DIAGONAL 188, TRANSV 99, CARRERA 98… y errores de dedo (CALLLE 21, CLLE 12, FIAGONAL 4) | Reglas de abreviatura **por empresa**, en Programación; en Rapilink cinco: CALLE, CRA, DIAGONAL, TRANSVERSAL, MANZANA |
| `GET /api/clientes/?ip=` con un valor imposible y con uno real (WispHub) | 0 filas / 1 fila de 7.711 | El filtro `ip` sirve: comprobar que una IP está libre es una llamada |
| Cuánto espera la app una respuesta (`api_client.dart`) | 20 s | Ni el alta en WispHub ni la activación de la ONU van dentro de un pedido de la app: corren en segundo plano y la app pregunta cómo van |
| Las 82 autorizaciones de ONU de la última semana en SmartOLT | Todas con zona, VLAN (300 o 301 en la OLT principal según el servidor, 302 en Sabanagrande) y el nombre en mayúsculas; **ninguna** con caja, dirección ni ID externo; Rapilink no usa presets | La VLAN sale del servidor del contrato; la zona la sugiere el barrio y el técnico la confirma; la caja no se manda (hay 4.522 con nombres repetidos) |
| `unconfigured_onus?sn=` con un serial imposible | 0 filas: filtra (por «contiene») | Se busca con cada valor escaneado del paso hasta que la red reconozca uno, y la fila se compara exacta |

**Qué se decidió.**

1. **El contrato lo arma el servidor; el técnico confirma.** El tipo de documento viaja aparte del número. Las autorizaciones (habeas data, centrales de riesgo) salen de la pantalla pero **siguen en el contrato**, tomadas de la solicitud y nunca del teléfono. La dirección pasa por las reglas de la empresa (`contrato_formato.abreviar`: solo palabras enteras; el barrio no se toca). El plan se elige de una lista; van todos los servidores del plan, el del corte del ticket primero y marcado. **La IP la pone el servidor al firmar**: la primera libre de ese servidor que no tenga otro contrato vigente; sin motor o sin libres, se firma sin IP, como antes. Las coordenadas se corrigen en un mapa y las del técnico ganan sobre las del ticket. `datos.ip_origen` y `datos.gps_origen` dicen de dónde salió cada una.
2. **Los rangos de IP de cada servidor se cargan en Programación**, y la lectura de ocupación quedó conectada (la marca `sincroniza_ocupacion_ip` en la herramienta que ya listaba los clientes, y la pantalla que la dispara).
3. **Los documentos del cliente no viajan a ningún ticket.** Marca de la plantilla por foto, `solo_en_la_plataforma` (no se reconoce por el nombre: otra empresa la llamará distinto); se saca antes del tope de ocho fotos por visita.
4. **Qué botón sale en qué paso lo dice la plantilla**, no la app: `pasos[].botones` (`contrato`, `reportar`, `ip`, `onu`), editable en Plantillas. Sin marcas, como antes. En Rapilink (v7 de «Instalación de fibra»): reportar en el paso 1, el contrato en el 2, «Activar la ONU» en el 3, la IP para copiar (no se edita) en el 4. En una instalación no sale «Inicio»: el servidor la da por iniciada cuando el técnico llegó al sitio.
5. **El material se precarga desde la regla que ya existía** (`ReglaDeConsumo`, con `precargar`, `orden_en_la_lista` y `cantidad_de_campo`), no desde una tabla nueva; las cantidades vienen puestas y el técnico las ajusta. Una línea puede decir de qué campo de la plantilla sale: la **cantidad** (los metros de fibra) o, en un equipo con serie, **la serie** (la ONU toma el serial escaneado y no se vuelve a escribir: 1.0.25). Una serie escaneada que no está en el kit del técnico se avisa y **se registra igual**: el equipo ya está en la casa, y la diferencia la cuadra la bodega.
6. **Los puntos de TV son una regla de la empresa por tipo de trabajo** (`PuntosDeTv`): en Rapilink, 1 punto = 2 conectores; desde 2, 2 por punto + 2 de entrada, y el spliter más chico que alcance **entre los que tiene el técnico**; máximo 5. La cuenta la hace la app, sin señal.
7. **«Activar ONU» en SmartOLT, construido APAGADO** (`ConfiguracionDeContrato.activar_onu`). Solo escribe si el proveedor lista la ONU esperando, con el lugar (OLT, placa, puerto) sacado de esa fila; el interruptor se lee pegado a la escritura; la puerta es humana (el técnico toca el botón); clave fija por pedido y sin reintentar lo que falló; confirma leyendo, y lo que no se ve a tiempo queda «en curso» y luego «por revisar», nunca «falló».
8. **El alta en WispHub sigue siendo lo último, y sigue apagada** (`crear_en_el_isp`). Mismo patrón: tres comprobaciones, puerta humana, idempotencia, y «no sé» no es «falló» —lo cambió la revisión de frontera del 25/11, que encontró que un resultado incierto contado como fallo podía terminar en un cliente duplicado—.

**Clase de riesgo, abierta para el dueño del producto.** `autorizar_onu_en_smartolt` quedó en R2 con los mismos asteriscos que el alta (`tests/test_m10a_gobierno_frontera.py`). Dar servicio a una ONU de un cliente que firmó contrato no está en la lista cerrada de §2, pero una ONU autorizada con la VLAN equivocada deja a ese cliente sin servicio hasta que alguien la corrija; por eso la puerta humana se queda mientras no haya autonomía ganada.

**Límites que quedan, a propósito.**

- La caja (ODB) no se manda a SmartOLT: con nombres repetidos, elegirla bien pide un dato que hoy no está en la orden.
- Una zona solo se sugiere si el barrio del contrato se parece a **una** zona de SmartOLT; con un empate no sugiere, y el técnico elige.
- La clave del WiFi del cliente y la del acceso remoto **no se guardan** en la orden: lo que se anota viaja en la nota al ticket, y una contraseña no va ahí.
- La regla de TV con los spliters cargados (2, 3 y 4 salidas) no alcanza para 5 puntos; si la empresa usa uno de 6 u 8, se agrega en el editor.

**VERIFICADO** (26/11/2026, entorno local con claves reales y `SIN_EFECTOS_EXTERNOS` encendido): backend, 9 archivos de `campo/tests/` (contrato, formato y plan, plantillas, material, TV, activación de la ONU, alta, fotos): **319 pasan**, y `makemigrations --check` sin cambios; motor, `test_activar_onu`, `test_alta_de_cliente`, `test_alta_ruta`, `test_rangos_de_ip`, `test_ocupacion_ip`, `test_m10a_gobierno_frontera`, `test_editor_config` y la guarda de arquitectura, en verde; web, 6 archivos, **71 pasan**; app, **1.491 pasan** (1 saltada, de antes) y `flutter analyze` con los mismos 14 avisos de antes. En vivo y sin escribir: un serial inventado → «no espera»; la ONU real que esperaba → OLT 3, placa 3, puerto 6, la VLAN 300 y las 60 zonas; el pedido recorrió la cadena entera (app → servidor → tarea → motor) y la guarda lo frenó en el último paso. La ONU siguió esperando. Las pantallas nuevas de la app se miraron en capturas con sus fuentes reales, no a ojo.

**NO VERIFICADO:** —al escribir esto— ninguna escritura real en WispHub; SmartOLT y WispHub se probaron de verdad el mismo día, en prueba vigilada (§8.36 y §8.38); la 1.0.25 en el teléfono del usuario; la regla de TV en una instalación real. Fallan, con o sin estos cambios, `test_la_accion_relee_la_asignacion` b y b2 («database table is locked»: carreras sobre SQLite; §6 pide Postgres para eso).

**En producción no llega solo:** las migraciones `campo` 0054–0059; las siete herramientas nuevas en la configuración de la empresa (tres del alta, cuatro de la ONU) y la marca de ocupación en la que ya existía, cargadas **sin pisar** lo que solo tiene la base —los rangos de IP viven ahí—; la plantilla v7, la lista de material con los códigos reales de la empresa, la regla de TV, la VLAN de cada servidor y los dos interruptores. El código primero y la configuración después: las herramientas usan marcas que el código de hoy en producción no conoce.

### 8.35 DECISIÓN — El contrato puede quedar a nombre de otra persona, y esa persona autoriza sus datos al firmar (26/11/2026)

**El error que lo originó.** El usuario: *«cuando el técnico llegue y el contrato se hace a nombre de otra persona, pero los otros datos siguen igual: solo cambiarían el nombre, el apellido y la cédula»*. La app ya dejaba cambiarlos —lo que manda el teléfono gana sobre la solicitud (§8.34, punto 1)—, así que no faltaba poder escribirlos. Lo que estaba mal es lo que el contrato **afirmaba**: las autorizaciones de habeas data y centrales de riesgo salían siempre de la solicitud, y el PDF habría dicho que la persona nueva las aceptó en una solicitud que llenó otra. Desde el 26/11 tampoco había dónde aceptarlas: las casillas se quitaron de la pantalla porque ya venían de la solicitud.

**Lo que se midió.** La oficina aprueba una solicitud mirando si el servicio llega a esa dirección (`solicitudes/gestion.py`), no a la persona: cambiar el titular en la casa no se salta ninguna revisión. El alta en WispHub ya toma los datos tal como se firmaron (`alta_en_el_isp.datos_del_alta`), no los de la solicitud.

**Qué se decidió.**

1. **«A nombre de otra persona» es un modo explícito de la pantalla** (`titular: "otro"`), no algo que se deduce de un nombre distinto. Vacía nombre, apellido y documento, pide el tipo de documento, y lo demás —teléfono, correo, dirección, plan, corte, coordenadas— sigue igual. Se puede volver a los datos de la solicitud.
2. **Con ese modo, el nombre, el apellido y el documento salen solo del teléfono**, sin caer a los de la solicitud. El mismo documento de la solicitud se rechaza: no es otra persona.
3. **Esa persona acepta ahí mismo las mismas dos autorizaciones que pide la solicitud**, con la misma regla: habeas data obligatoria, centrales de riesgo no. Sin habeas data no se firma a su nombre. El contrato las guarda con la hora de la firma y `donde: "al_firmar"`, y el PDF dice «aceptadas por el suscriptor al firmar» y que no es quien hizo la solicitud. Los textos los manda el servidor con el nombre de la empresa (`para_otro_titular`); un servidor viejo no los manda y la app no ofrece el botón.
4. **Una cédula que cambia sin el modo** (una app vieja, o un número mal escrito en la solicitud) se firma como antes y queda `documento_cambiado`; la app nueva advierte en la pantalla. No se bloquea: corregir un dígito mal escrito es legítimo y la app vieja sigue en los teléfonos.
5. **La oficina ve a nombre de quién quedó** en Instalaciones, porque con esos datos se crea el cliente en el proveedor. Solo viaja el titular cuando es otra persona.

**Límites, a propósito.** La orden y el ticket siguen con el nombre de quien pidió el servicio: son la solicitud, no el contrato. Los textos de las dos autorizaciones (y los de la solicitud pública, que además nombran a una empresa fija en el código) todavía no son configuración de cada empresa; corregirlo es tarea aparte, junto con los de la solicitud.

**VERIFICADO** (entorno local): `campo/tests/test_contrato_de_servicio.py` grupo K, 16 casos (datos nuevos, autorizaciones de la persona nueva y no de la solicitud, sin habeas data no se firma, sin caer a los datos de la solicitud, tipo de documento, el mismo documento, la cédula cambiada sin decirlo, el PDF en los dos casos, la oficina, el alta); contrato + formato + alta + `solicitudes/tests`: **247 pasan**. Web: Instalaciones y contrato, **19 pasan**, y `svelte-check` sin errores en esa página. App: 5 pruebas nuevas; **1.496 pasan** y `flutter analyze` con los 14 avisos de antes. La pantalla se miró en capturas con sus fuentes reales.

**NO VERIFICADO:** la 1.0.26 en el teléfono del usuario.

### 8.36 DECISIÓN — La primera ONU activada de verdad: el modo es obligatorio, el rechazo dice por qué y la prueba vigilada abre una sola puerta (26/11/2026)

**El error que lo originó.** La prueba vigilada de «Activar ONU» (§8.34, punto 7), con el permiso explícito del usuario para UNA ONU de prueba (OLT 3, placa 3, puerto 15) que él mismo borró después en SmartOLT. Tres tropiezos seguidos: la primera búsqueda no la encontró y 23 s después sí; la guarda del entorno la frenó, como debía; y con la puerta abierta el proveedor contestó **400 dos veces sin que quedara por qué**: Dexter solo guardaba «rechazó la autorización».

**Lo que se midió** (todo leído, salvo la autorización autorizada por el usuario):

| Qué | Resultado |
|---|---|
| El motivo del 400, ya guardado | `Invalid parameters: Allowed values for ONU mode are 'Routing', 'Bridging'`: el modo es **obligatorio**, aunque el OpenAPI del proveedor solo exige `olt_id`, `pon_type` y `sn` |
| El modo de las ONU que Rapilink autorizó en las dos semanas anteriores (solo `mode` y el tipo, sin datos de cliente) | **112 de 112 en `Routing`** |
| El tipo que trae la fila de la ONU que espera | Es uno de los 22 de la cuenta: sirve tal cual |
| La autorización con `onu_mode=Routing` | 200, y la lectura la confirmó enseguida: **«ONU activada en la red»** |

**Qué se decidió.**

1. **El modo es dato de la empresa**, no código: `argumentos_fijos: {onu_mode: Routing}` en la herramienta de Rapilink (YAML y base). Otra empresa que entregue en puente pone `Bridging`.
2. **Un rechazo dice por qué.** Del error del proveedor se guarda SOLO el texto del motivo, en una línea de 160 caracteres como máximo, en el registro del pedido, que el técnico y la oficina ya ven (`activar_onu.motivo_del_rechazo`). Nunca la respuesta entera, nunca al log.
3. **La prueba vigilada abre una sola puerta.** `EFECTOS_EXTERNOS_PERMITIDOS` (en `nucleo/seguridad/entorno.py`): las herramientas que nombra, por su nombre exacto, pueden escribir afuera aunque `SIN_EFECTOS_EXTERNOS` esté puesto; todo lo demás sigue sin salir, WhatsApp no la mira, y lo que sale pasa igual por la frontera entera y queda escrito en el log. Vacía por defecto; se abre con permiso explícito y se cierra al terminar (así se hizo). Apagar `SIN_EFECTOS_EXTERNOS` para una prueba abría todo lo demás mientras durara.
4. **La app vuelve a buscar sola** la ONU recién conectada: cada 8 s, hasta 8 veces, diciendo «sigo buscando».

**VERIFICADO:** la ONU de prueba quedó autorizada y confirmada leyendo; el permiso se cerró enseguida y la variable quedó vacía; `tests/test_activar_onu.py` (el modo viaja; el motivo del rechazo, corto, de las claves de siempre), `tests/test_entorno_sin_efectos.py` (sección 9: sale solo la nombrada, ni un prefijo ni un pedazo del nombre, WhatsApp sigue sin enviar, vaciada vuelve a bloquear) y la guarda de arquitectura, en verde; app `activar_onu_test.dart` 6.

**NO VERIFICADO:** la configuración que dejó SmartOLT (VLAN, zona, nombre): el usuario la borró antes de leer la ficha. Que SmartOLT use el serial como identificador externo cuando no se manda uno es **inferido**: la confirmación por el serial funcionó. Producción no se tocó: allá falta cargar el modo en la configuración, con lo demás de §8.34.

### 8.37 DECISIÓN — El efectivo que cobra el técnico se anota en la orden y la oficina lo recibe (26/11/2026)

**El error que lo originó.** El usuario, antes de probar el alta en WispHub: *«falta aún registrar el dinero que recibe el técnico»*. No había nada: lo único parecido era `registrar_pago`, que aplica un pago a una factura de WispHub y es una acción **crítica** (mueve dinero, §2). Y WispHub solo tiene un «costo de instalación» en su módulo de instalaciones, que Rapilink no usa (medido el 12/11/2026).

**Lo que decidió el usuario** (preguntado con las opciones a la vista): el técnico cobra **la instalación y los equipos o el material extra**, **solo en efectivo**, **escribe cuánto recibió**, y queda **en Dexter y la oficina lo recibe**: ve cuánto debe entregar cada técnico y marca «recibido». **No toca WispHub.**

**Qué se decidió.**

1. **Lo cobrado es un dato de la orden, no una cola nueva.** Un campo de número de la plantilla lleva la marca `dinero` (casilla en el editor de Plantillas). Así cada empresa decide qué conceptos cobra, en qué paso y si es obligatorio, y el dato viaja como cualquier otro: se anota sin señal y sube solo. Nunca negativo (mínimo 0). La app lo dibuja con «$», solo dígitos, y «efectivo»: un «80.000» con punto no puede leerse como ochenta.
2. **Lo que se guarda es la ENTREGA** (`campo/dinero.py`, `EntregaDeDinero`, migración 0060): una fila por orden y entrega, quién la recibió y cuándo, que no se borra. Lo pendiente se **calcula** —lo cobrado menos lo entregado—: si el técnico corrige la cifra después de entregar, la diferencia aparece sola, en las dos direcciones.
3. **Recibir exige la cifra que se vio.** La pantalla manda el monto de cada orden; si en el medio cambió o ya se recibió, no se recibe nada (409) y se dice cuál cambió. Todo o nada. La orden de otro técnico, o de otra empresa, no se recibe.
4. **«Dinero de técnicos»** (menú Campo, solo roles de gestión): cuánto tiene cada técnico por entregar, de qué órdenes y por qué concepto, «Recibí $X de …» con confirmación, y las últimas entregas. Si la API falla lo dice; no muestra «nadie debe nada».
5. **El técnico de una orden** es su técnico principal. No es acción crítica (no mueve dinero de nadie: la oficina deja constancia de que contó efectivo), y por eso no pide aprobación; sí pide rol de gestión.

**Límites, a propósito.** No hay recibo para el cliente ni pago en WispHub: si se quiere aplicar a la factura, es `registrar_pago`, crítica y con aprobación, y es otra decisión. Transferencias y datáfono no: el usuario eligió solo efectivo. La pantalla recorre todas las órdenes con dinero de la empresa en cada carga; con muchos meses de historia habrá que acotarla.

**VERIFICADO** (entorno local): `campo/tests/test_dinero_de_los_tecnicos.py`, **20** (la marca llega al esquema y no se pierde al republicar; sin negativos; por técnico, orden y concepto; sin ceros, canceladas ni otra empresa; recibir, dos veces no, cifra cambiada no y nada a medias, la diferencia tras corregir, el de otro técnico no, pedidos mal formados, solo gestión); plantillas, material, TV, esquema y formulario: **119** en total. Web: «Dinero de técnicos» **8** y menú **10**; `svelte-check` sin errores en lo tocado; la página abre en el servidor local (200). App: **1.498** pasan, `flutter analyze` con los 14 avisos de antes. «Instalación de fibra» v8 en local con «Valor de la instalación» (obligatorio) y «Equipos o material extra».

**NO VERIFICADO:** un cobro anotado en el teléfono y recibido en la pantalla (la 1.0.28 todavía no está en el teléfono del usuario).

### 8.38 DECISIÓN — La IP del contrato se pregunta en vivo, y un formulario vacío no borra la configuración (26/11/2026)

**El error que lo originó.** Dos, el mismo día, en la prueba vigilada del alta en WispHub (con el permiso explícito del usuario para los clientes de prueba que se hicieran; él los borra después).

1. **El primer contrato salió con una IP ajena.** El alta la frenó antes de crear («esa IP ya la tiene otro cliente»), como debía, pero el contrato ya estaba firmado con ella. Medido, solo leyendo: la oficina le había dado esa IP a un cliente nuevo a las 15:57, y la foto de ocupación era de las 20:00 del día anterior. La foto estaba bien (el rango tenía 251 tomadas y esa era un hueco); estaba vieja.
2. **Guardar en Programación → Configuración borró la configuración del contrato** (en el entorno local): servidores, VLAN, reglas de la dirección e interruptores. El registro del backend lo mostró: un guardado bueno a las 17:28:43 y, siete segundos después, dos guardados vacíos. Causa, reproducida en un navegador real: `use:enhance` sin opciones reinicia el formulario después de guardar, y en esa pestaña —que se dibuja en el navegador— eso deja las casillas sin los datos; el formulario guarda TODO junto, así que el siguiente «Guardar» mandó el vacío. Contraprueba: sin el arreglo, la pantalla quedó sin datos después del primer guardado; con el arreglo, dos guardados seguidos no cambian nada.

**Qué se decidió.**

1. **Antes de poner una IP en un contrato se le pregunta al proveedor si sigue libre** (`/interno/red/ip-libre`, solo sí/no, con la misma herramienta y la misma lectura que usa el alta). La tomada se salta; hasta 5 preguntas (el teléfono espera la firma). Si no se puede preguntar, se usa la de la foto como antes: el alta la vuelve a mirar antes de crear, y una lectura caída no impide firmar.
2. **Los formularios de configuración no se vacían al guardar** (contrato, rangos de IP, marca de agua, seguimiento, material).
3. **Y el servidor no lo aceptaría de todos modos:** un guardado del contrato sin ningún servidor, cuando hay servidores cargados, no se guarda y dice por qué; lo mismo con los rangos de IP si todos llegan vacíos y había. Si no se puede leer lo guardado, tampoco.

**Lo que se recuperó.** La configuración local se restauró de lo cargado el 25/11 (las reglas, del registro de la sesión) y de lo leído ese día (servidores y VLAN). La respuesta de la configuración restaurada mide **825 bytes, exactamente** lo que midió el último guardado bueno: el NIT y las condiciones estaban vacíos.

**La prueba del alta, con el arreglo puesto:** la primera candidata estaba tomada en vivo y se saltó; con la segunda, el cliente quedó creado (servicio 8039) y se confirmó leyendo: zona, plan, nombre, documento y coordenadas iguales al contrato, estado Activo, router asignado, facturas sin pendientes. Aviso esperado: sin la credencial `CLAVE_ROUTER_WIFI` no se manda la clave del WiFi. El permiso angosto y el interruptor local se cerraron enseguida.

**En producción el riesgo del formulario existe hasta desplegar este arreglo**: guardar dos veces seguidas el contrato en Programación → Configuración puede borrarlo.

**VERIFICADO:** motor `test_rangos_de_ip` (sección 9: tomada/libre/no se pudo/IP inválida, y nada de la ficha en la respuesta), `test_alta_de_cliente`, `test_alta_ruta` y la guarda de arquitectura; backend contrato + alta **133** (la tomada se salta y se para al dar con una libre; sin respuesta, la de la foto; todas tomadas, ninguna y con tope); web Programación **47** (5 nuevas: el contrato sin servidores con servidores cargados no se guarda; una empresa sin servidores sí; sin poder leer, no; los rangos vacíos no; vaciar uno con los otros escritos, sí); `svelte-check` sin errores nuevos en lo tocado; en el navegador, los dos guardados seguidos y la contraprueba.

### 8.39 DECISIÓN — La instalación se crea al finalizar, la valida una persona en Dexter y el ticket se cierra cuando el técnico entrega (26/11/2026)

**El error que lo originó.** Tras la primera alta real (§8.38), el usuario corrigió el proceso: *«en instalaciones se crea instalación y después un encargado valida si todo está bien y activa, que pasa a cliente; las validaciones son que los archivos coincidan y los datos, y que los archivos estén adjuntados»*, y *«cuando el técnico manda finalizar trabajo entra en validación humana, y si aprueba la instalación se le informa al técnico para que valide servicio y entregue al cliente, y después cierra el ticket»*. Dexter creaba un **cliente activo al firmar**, y el Supervisor automático podía aprobar y cerrar el ticket de una instalación sin que nadie la mirara.

**Lo que se midió** (solo lectura): `/api/instalaciones/` es **otra lista** que la de clientes, con los mismos campos (número de servicio, IP, costo de instalación, serial de la ONU, estado «Instalación»); su filtro `ip` filtra (valor imposible → 0, el real → 1) y `estado_instalacion` también. La API **no permite adjuntar archivos** a un cliente ni a una instalación (solo a tickets), y los documentos ya eran «solo en la plataforma» (§8.34): por eso **la validación vive en Dexter**. «Activar servicio» (`/api/clientes/activar/`) existe en la documentación; que convierta una instalación en cliente **no está medido**.

**Qué se decidió** (las opciones las eligió el usuario):

1. **Interruptor de la empresa** `validar_antes_de_activar` (Programación). Encendido: al firmar no se crea nada; al **«Finalizar trabajo»** el alta sale **como instalación** (`?instalacion`, estado «nueva»), ya con el **costo de instalación = el valor que anotó el técnico** (el dato de dinero marcado `costo_de_instalacion` en la plantilla) y el **serial de la ONU** activada. El contrato queda en el estado nuevo `instalacion`.
2. **Una IP está tomada si la tiene un cliente O una instalación**: las búsquedas por IP miran las dos listas (marca `son_instalaciones` en la configuración), también la pregunta en vivo de la firma y la confirmación de que la instalación quedó creada.
3. **Aprobar = activar.** El encargado aprueba en **Instalaciones → «Por activar»** (contrato, lo que revisó Dexter, las fotos; o «Devolver al técnico»). El motor activa por la **puerta humana de quien aprobó**, solo si la instalación existe con ese número y es de ese contrato, con clave fija por pedido, sin reintentar lo que falló, y confirma **leyendo** que aparece como cliente. Clase de riesgo R2 con los asteriscos del alta (abierta para el dueño del producto).
4. **Activada, la orden queda aprobada y al técnico le llega «valida el servicio y entrégalo»**; el ticket **no** se cierra. En la app la orden muestra «En validación» y, aprobada, «Servicio validado y entregado»; al confirmarlo se cierra la orden y **ahí** el ticket del proveedor.
5. **Nadie más la aprueba**: el «Aprobar» de Programación responde que es una instalación, y el Supervisor automático ni la cierra ni la devuelve.
6. **Lo que Dexter revisa solo** (además de lo que ya revisaba: datos y fotos obligatorios, material, análisis de cada foto): contrato firmado (en duda si la cédula cambió), ONU activada en la red, dinero anotado. Lo que falta queda **en duda**, nunca bloquea solo.

**Límites.** Las revisiones que leen documentos —cédula = contrato, recibo = dirección— **no están construidas todavía**: piden un propósito de visión propio en el motor que compare sin transcribir. La revisión del cierre no se puede probar en SQLite (usa una consulta JSON de PostgreSQL); los 24 fallos de `test_cierre_por_el_supervisor` en SQLite ya existían.

**VERIFICADO** (local, con la guarda `SIN_EFECTOS_EXTERNOS`): motor `test_alta_de_cliente` (secciones 23–25: costo y serial, IP de una instalación tomada, activación una vez y leyendo, ya cliente, no encontrada, interruptor, rechazo, en curso, idempotencia, esquema), `test_alta_ruta` (sección 9), `test_m10a_gobierno_frontera`, guarda de arquitectura; backend `test_instalacion_validada` **24** y 271 de las suites vecinas; web Instalaciones **13**, `svelte-check` sin errores, la pestaña abre en el servidor local; app **1.501** y la 1.0.29 firmada.

**NO VERIFICADO:** que `/api/clientes/activar/` pase una instalación a cliente (prueba vigilada pendiente, autorizada el 26/11); la lectura de documentos con IA.

**En producción:** la migración 0061, las herramientas nuevas en la configuración (sin pisar lo que solo tiene la base), marcar el costo en la plantilla y el interruptor.

### 8.40 DECISIÓN — Cuando la API del proveedor no alcanza, el motor entra a su panel web, declarado en la configuración (26/11/2026)

**El error que lo originó.** El usuario decidió que el cliente firme **solo el contrato de WispHub** (no uno de Dexter), que la instalación se cree al confirmar el contrato y que los documentos queden en el contrato de WispHub. La API de WispHub **no tiene contratos, firmas ni archivos de un cliente** (58 rutas medidas): todo eso vive solo en su panel web.

**Lo que se midió** (26/11, en vivo, solo leyendo, sobre la instalación de prueba 8039 y con el usuario web que la empresa cargó en Configuración → Credenciales): el panel entra con un formulario con un campo oculto de seguridad, sin captcha; `agregar-contrato/<servicio>` redirige a `editar-contrato/<contrato>` (8039 → 4928); ese formulario ya trae el texto del contrato lleno desde la plantilla (≈47 mil caracteres), la firma vacía y un campo para varios archivos; el enlace para firmar sale en el `href` de `#auto-login` de `generar-link-contrato/<usuario>/<servicio>` y **entra al portal del cliente sin clave** (y por `http`, no `https`); el `usuario` que pide sale en la lista de `/api/instalaciones/` y coincide con el del enlace. Y **a la quinta entrada en menos de una hora el panel contestó HTTP 429**.

**Qué se decidió.**

1. **Un tipo de herramienta nuevo, `web`**, genérico (`nucleo/herramientas/web.py`): entrar, abrir una página, **reenviar un formulario tal como viene** cambiando solo lo que se nombra, y leer un dato (de la dirección final, de un campo o de un atributo). Las rutas, los nombres de los campos y los **nombres** de los secretos van en la configuración (`SesionWeb`, `PasoWeb`, `CapturaWeb`). El núcleo no nombra al proveedor (la guarda de arquitectura sigue en verde).
2. **El mismo último metro que la API**: antes de la primera petición pasa por `http._exigir_frontera` —sin permiso de la frontera no escribe, y con `SIN_EFECTOS_EXTERNOS` no escribe afuera—. El esquema le prohíbe ser invocable por un servicio y estar en el catálogo de un rol.
3. **Lo leído no se guarda**: de una página sale solo lo que una captura nombra; la firma vuelve como sí/no. El enlace de firma **no se guarda en ningún lado**: se pide cuando el técnico lo va a abrir.
4. **Se entra una vez y la sesión se reusa** (por el 429): si el panel la cerró, se vuelve a entrar una sola vez y solo si el formulario no salió; tras una entrada frenada o rechazada se **espera** (15 y 5 minutos) sin tocar el panel, para no bloquear el usuario con que trabaja la oficina. Cambiar la credencial levanta la espera.
5. **«Ya salió» se distingue** (`ErrorWeb.envio`): si el formulario se envió y algo falló, nadie sabe si el proveedor lo aplicó, y quien llama mira antes de repetir.
6. **Reenviar no borra una firma**: el contrato se guarda tal como viene, sin forzar la firma a vacío. Se cambió del plan inicial («firma vacía») para que un segundo guardado después de que el cliente firmó no la borre.
7. Tres herramientas de Rapilink en la configuración: `preparar_contrato_en_wisphub` (escribe, **R2** con un asterisco: entra con el usuario web de la empresa, que en el panel puede todo), `enlace_de_firma_en_wisphub` y `firma_del_contrato_en_wisphub` (lecturas).

**VERIFICADO** (local): `tests/test_panel_web.py` **60** comprobaciones contra un panel de mentira que se porta como el medido (campo de seguridad con comillas simples, redirección, formulario con texto, firma, opciones, casillas y archivos, enlace en atributo, 429, sesión que cae), y mata las cinco mutaciones probadas (sin último metro, sin quitar el salto inicial del texto, reenviar tras «ya salió», sin espera, sin reusar la sesión); guarda de arquitectura, `test_editor_config`, `test_entorno_sin_efectos`, `test_alta_de_cliente`, `test_activar_onu`, `test_alta_ruta` y `test_m10a_gobierno_frontera` en verde; la configuración completa valida y la base local quedó en la v14 con los rangos de IP intactos. **Contra WispHub real** (solo lectura, 26/11, con el usuario web de la empresa): por el motor y la configuración de la base, `firma_del_contrato_en_wisphub` sobre el contrato 4928 devolvió `firmado: False` y `enlace_de_firma_en_wisphub` sobre la 8039 devolvió un enlace con la forma medida (`http://clientes.….io/login-panel/<token de 3 partes>/`), **las dos con UNA sola entrada** al panel.

**Dos guardados vigilados del contrato 4928** (con permiso, 26/11): WispHub contestó HTTP 200 **sin redirigir** y con la razón dentro de la página —*«El tamaño del archivo es muy pequeño… mínimo 1.0 KB»* (las imágenes generadas pesaban menos)—; el texto del contrato quedó con el mismo largo y la misma huella, la firma vacía y ningún archivo. De ahí dos cambios: el peso mínimo por archivo va en la configuración (`archivo_minimo_bytes: 1024`) y se frena antes de enviar, y un rechazo trae lo que el panel escribió (`ErrorWeb.avisos`, con números y correos tapados). `test_panel_web` pasó a **63**.

**El tercer guardado vigilado, con dos imágenes de ~70 KB, sí quedó**: WispHub **redirigió** (la señal de éxito configurada), el texto del contrato quedó idéntico y la firma vacía. La imagen del **bloque «Archivo + Título»** (`form-0-*`) apareció en la pestaña **«Subir Archivos»** del cliente, con su título (lo confirmó el usuario en pantalla); la del campo múltiple `archivo` **no apareció en ningún lado**. Por eso la herramienta usa ahora `bloque_de_archivos`: una fila por archivo, cada una con su título, y el total de filas recontado; el campo múltiple salió de la configuración. `test_panel_web` pasó a **75** (y mata la mutación que deja la fila vacía de la plantilla). Base local v16.

**NO VERIFICADO:** varias filas del bloque en un solo guardado (se probó una); que la firma hecha por el portal aparezca en `contrato-firma`; cuánto duran el enlace y la sesión.

**En producción:** las credenciales web en Configuración → Credenciales y las tres herramientas en la configuración (sin pisar lo que solo tiene la base).

### 8.41 DECISIÓN — El cliente firma el contrato del proveedor: al confirmar se crea la instalación y Dexter guarda ese contrato con la cédula y el recibo (26/11/2026)

**El error que lo originó.** El cliente firmaba un contrato de Dexter y en WispHub no quedaba ni el contrato ni los documentos: alguien tenía que subirlos a mano en «Subir Archivos». El usuario decidió: *el cliente firma SOLO el contrato de WispHub*, *la instalación se crea al confirmar el contrato*, la cédula y el recibo van a «Subir Archivos» del cliente (*«Sí, a Subir Archivos»*; al ticket siguen sin ir, §8.34) y la app **no deja confirmar hasta que esas fotos estén subidas** (*«Exigirlas antes de confirmar»*). El motor ya sabía manejar el panel (§8.40).

**Qué se decidió.**

1. **Interruptor de la empresa** `firma_en_el_proveedor` (Programación → contrato; exige «Crear al cliente en el proveedor» y «Una persona valida la instalación», que desde hoy también se ven y se cambian ahí). Queda fijo en cada contrato al confirmarlo.
2. **Confirmar sin firma.** La app no muestra la firma de Dexter: «Confirmar contrato». El servidor exige las fotos marcadas «solo en la plataforma» de esta vuelta (cédula por delante y por detrás, recibo) y, si falta alguna, dice cuáles. El PDF de Dexter se arma igual, con «Firma en el contrato del proveedor de servicio» en vez del recuadro.
3. **La instalación se pide al confirmar**, como instalación. Creada (`alta_en_el_isp._creado`), se pide **preparar el contrato del proveedor**: el motor comprueba que la instalación existe con ese número y es de ese contrato, saca de esa fila el usuario del cliente, y guarda el contrato tal como viene de la plantilla, sin firma, con los documentos en «Subir Archivos» (uno por fila, con su título), por la **puerta humana de quien confirmó**, una vez por pedido. Queda `lista` con el número del contrato del proveedor.
4. **«Firmar en WispHub»** pide el enlace cada vez (entra al portal del cliente sin clave: **no se guarda, no se registra, `no-store`**) y lo abre en el navegador del teléfono. **«Ya firmó: comprobar»** lo lee en el proveedor (sí/no) y deja el contrato `firmada`.
5. **«No se sabe» no se reintenta solo**: si el contrato salió y no se supo si quedó, va `por_revisar` (pedirlo otra vez sube los documentos otra vez); lo vuelve a pedir una persona desde «Por activar», después de mirar. `fallida` (el proveedor dijo que no, o nada salió) se puede volver a pedir.
6. **La revisión del cierre** dice cómo está la firma: firmada ✔, lista o preparándose en duda, fallida o por revisar ✖. Y en «Por activar» ya no sale «la revisión no se pudo calcular» en una instalación aprobada: la revisión solo aplica a lo que nadie validó.

**VERIFICADO** (local, con la guarda `SIN_EFECTOS_EXTERNOS`): motor `test_contrato_del_proveedor` (preparar una vez por la puerta humana con el usuario de su instalación, cero escrituras si no es suya, interruptor, «no se sabe», documentos, enlace fuera del registro, firma sí/no, rutas) y mata tres mutaciones; guarda de arquitectura y `test_panel_web` en verde; backend `test_contrato_del_proveedor` **23** (incluido que el reintento de la oficina, si la instalación falló, la vuelva a pedir COMO INSTALACIÓN y no como cliente activo) y 164 de las suites vecinas; web 74 (Instalaciones, Programación, contrato); app 23 de la pantalla del contrato. Base local v17 y migración 0062 aplicada.

**VERIFICADO CONTRA WISPHUB REAL** (prueba vigilada con permiso, 26/11 noche, OT-22): el técnico confirmó sin firma con la cédula y el recibo subidos → se creó la instalación → el PRIMER intento de preparar el contrato falló sin escribir nada: en una instalación **nueva** «agregar contrato» no redirige, muestra el formulario ya lleno y el contrato se crea al guardarlo (con la 8039 anterior el contrato ya existía porque el usuario lo había abierto a mano). Se corrigió en la configuración —primero guardar en «agregar contrato», después volver a abrirlo para leer el número— y el backend ahora guarda la razón del motor junto al mensaje. El segundo pedido quedó `lista`; leído en el panel: el contrato es el de ese cliente, con el texto de la plantilla y **los tres documentos, una fila cada uno, en un solo guardado**. El usuario abrió «Firmar en WispHub», firmó en el portal y «Ya firmó: comprobar» lo dejó `firmada`: **la firma del portal queda en `contrato-firma`**. Todo con una entrada al panel por proceso, y el enlace no apareció en ningún registro. Al terminar se cerraron los permisos y los interruptores.

**NO VERIFICADO / PENDIENTE:** en la app, un «Volver a intentar» para cuando el proveedor dijo que no (hoy la oficina no lo ve en «Por activar» hasta que la orden se finaliza); **paso 4**: el costo y el serial al finalizar, y las fotos del trabajo en «Subir Archivos».

**En producción:** la migración 0062, las marcas y `campo_usuario` en la configuración, y encender el interruptor.

### 8.42 DECISIÓN — Al finalizar, las fotos del trabajo a los archivos del cliente; al aprobar, el serial; el costo se anota antes de confirmar; la ubicación de la ONU a SmartOLT (26/11/2026)

**El error que lo originó.** Con el cliente firmando en el proveedor (§8.41), la instalación se crea al confirmar el contrato, antes de que se conozcan el costo de instalación, el serial de la ONU y las fotos del trabajo, que antes viajaban al crear la instalación al finalizar.

**Lo que se midió** (26/11, con la OT-22, prueba vigilada con permiso):
- La API **no deja editar una instalación**: son otra lista, y `GET /api/clientes/<id>/` de una instalación da 404.
- El formulario web de editarla trae unos 70 campos, y algunos vienen **rellenados con valores que el proveedor no tiene guardados** (la clave del WiFi): reenviarlo cambiaría datos del cliente. Se descartó.
- Los archivos del cliente tienen un formulario propio (`/clientes/agregar-multiple-documento/<usuario>/`). Su página deja todos los archivos en `archivo` y además uno por fila con título, y así se reenvía.
- Sobre el cliente ya activado, el `PUT` parcial **escribió el serial y leyó igual**, pero **ignoró `costo_instalacion` en silencio** (200, y el costo siguió vacío).
- La ubicación por serial en SmartOLT quedó guardada.

**Qué se decidió** (las opciones las eligió el usuario):
1. **Al «Finalizar trabajo»**, las fotos del trabajo (no la cédula ni el recibo, que ya subieron con el contrato) van a «Subir Archivos» del cliente, con el título de la plantilla.
   - Pasa por la puerta humana, una vez por pedido.
   - Antes comprueba que la instalación sea de ese contrato **y que el usuario de la ruta sea el suyo**: ese usuario decide en los archivos de quién quedan.
   - Depende de que el contrato se haya preparado en el proveedor, no de cómo estén los interruptores ese día.
   - Si fallan, «Volver a subir las fotos» en «Por activar»: lo puede pedir quien ve la orden cuando el proveedor dijo que no, y solo gestión cuando no se sabe si quedaron.
2. **Al aprobar**, cuando la instalación ya es cliente, el **serial de la ONU** se escribe en el cliente.
   - Puerta humana de quien aprobó.
   - Solo si es cliente con ese número y de ese contrato.
   - Se confirma leyendo.
3. **El costo de instalación se anota ANTES de confirmar** (el proveedor solo lo toma al crear la instalación).
   - El servidor no deja confirmar sin él, igual que con la cédula y el recibo, y viaja en el alta.
   - En la plantilla «Valor de la instalación» pasó al paso «Contrato y documentos» (local: versión 11).
4. **Con la ONU activada, sus coordenadas en SmartOLT** (el usuario: *«que las mismas coordenadas también las ponga en SmartOLT»*).
   - Son las del contrato, por el camino ya medido de «guardar ubicación», identificando la ONU solo por su serial: WispHub ya las recibió al crear la instalación.
   - La revisión del cierre dice si quedó.
5. **En la app, «Volver a intentar»** el contrato del proveedor cuando el proveedor dijo que no; si no se sabe si quedó, lo decide la oficina. App 1.0.32.

**VERIFICADO CONTRA WISPHUB Y SMARTOLT REALES** (OT-22, con permiso): ONU activada y su ubicación guardada en SmartOLT; las siete fotos del trabajo en «Subir Archivos» con su título (el usuario lo vio en pantalla), junto a la cédula y el recibo; «Aprobar y activar» la pasó a cliente; el serial quedó escrito y leído igual; el costo no (de ahí el punto 3).

**VERIFICADO** (local):
- motor `test_completar_cliente` (mata dos mutaciones), `test_contrato_del_proveedor` (fotos solo al usuario de esa instalación), `test_panel_web` (todos en el campo múltiple y además uno por fila), `test_m10a_gobierno_frontera` (las dos herramientas nuevas en R2) y la guarda de arquitectura;
- backend: `test_costo_y_serial_al_activar` 10, `test_ubicacion_de_la_onu` 6, `test_contrato_del_proveedor` 34 y 173 de las suites vecinas;
- web Instalaciones 16; app 25 de la pantalla del contrato.
- Migraciones 0063–0065 aplicadas en local; base de configuración v21.

**VERIFICADO también el costo** (OT-23, con permiso, la misma noche): el técnico anotó el valor en el paso del contrato, confirmó, y la instalación nueva quedó en WispHub con `costo_instalacion: 50000` (leído en la lista de instalaciones).

**En producción:** migraciones 0062–0065, las herramientas nuevas en la configuración (sin pisar lo que solo tiene la base), mover «Valor de la instalación» al paso del contrato en la plantilla y encender los interruptores.

### 8.43 DECISIÓN — Dexter lee las tareas de WispHub donde vienen, y la activación lee la suya (27/11/2026)

**El error que lo originó.** Terminando la OT-23, el primer «Aprobar y activar» no la pasó a cliente: WispHub aceptó el pedido, Dexter esperó 4 minutos sin verla en la lista de clientes y la dejó «por revisar». Un segundo pedido sí la activó. Al guardar esa vez la respuesta, se midió:
- WispHub contesta `{"task_id": ..., "warnings": []}`.
- Su tarea va de `PROGRESS` («Conectando al RouterBoard») a `SUCCESS` («Activación Masiva Exitosa en RBs: …»), y **anida el estado y el mensaje** en `{"task": {"status": ..., "result": ...}}`.
- La configuración buscaba `status` arriba. **Dexter nunca había podido ver si una tarea de WispHub fallaba**; ni la del alta.

**Qué se decidió.**
1. `ParametrosDeTarea` lee el estado y, nuevo, el mensaje (`campo_resultado`) con un nivel de anidamiento.
   - Rapilink: `task.status` y `task.result`.
   - El mensaje del proveedor va tapado: números largos y correos fuera.
2. La activación anota el id de la tarea que devuelve el pedido (`campo_tarea` en `ParametrosDeActivacion`) y, mientras espera ver al cliente, **lee la tarea**.
   - Si el proveedor dice que falló, la activación queda **fallida en ese momento, con el mensaje del proveedor**, y la oficina puede volver a aprobar.
   - Si la tarea sigue corriendo, sigue «en curso». Una tarea que terminó no reemplaza leer al cliente: lo que confirma sigue siendo la lista.
3. El texto del serial cuando no hay nada que escribir: «la ONU no se activó desde la app» (ya no menciona el costo, que va al confirmar).

**VERIFICADO:**
- motor `test_alta_de_cliente` (sección 24b: falla con el mensaje tapado, lee la tarea que devolvió el pedido, «en curso» mientras corre, sin `campo_tarea` no se lee nada, resultado en bloque) mata las dos mutaciones probadas (leer el estado arriba, no leer la tarea);
- `test_alta_ruta`, `test_completar_cliente`, `test_contrato_del_proveedor` y la guarda de arquitectura en verde;
- **contra WispHub real, solo leyendo**: la tarea de la activación de la OT-23 se lee «terminada: Activación Masiva Exitosa en RBs: corte-15-servidor-1».
- Base local v22.

**NO VERIFICADO:** el nombre del estado de una tarea que FALLA en WispHub (`FAILURE`/`REVOKED` son los habituales de ese sistema de tareas; no se ha visto uno).

### 8.44 DECISIÓN — Lo que cerraron las revisiones de seguridad antes del despliegue del contrato de WispHub (27/11/2026)

**El error que lo originó.** Antes de subir a producción los 15 commits de la instalación con el contrato de WispHub (§8.40–§8.43), se pasaron la auditoría de frontera y la revisión de privacidad (CLAUDE.md §11.2). Ninguna encontró un bloqueo, pero sí siete puntos importantes. El más serio: **la foto de la cédula y la del recibo se mandaban a la visión de la IA**, y su descripción (nombre, número, fecha de nacimiento) quedaba guardada en claro en la base, contra la marca «solo en la plataforma» que la empresa puso a esas fotos (§8.41). El usuario pidió arreglarlo todo, lo importante y lo menor; que esas fotos salgan de la visión, y que el enlace de firma se abra dentro de la app.

**Qué se decidió.**
1. **Privacidad.**
   - Una foto marcada «solo en la plataforma» **no se manda a la visión de la IA**: no deja análisis ni fila. Si la plantilla no se puede leer, no se manda ninguna.
   - **El enlace de firma se abre dentro de la app** («Firma en WispHub»), en una vista que borra cookies, caché y almacenamiento al abrirse y al cerrarse. Ya no queda en el historial ni en la sincronización del navegador del teléfono, desde donde cualquiera podía volver a entrar al portal del cliente sin clave.
   - **El enlace va siempre por https**: el motor cambia `http://` por `https://`, y la app no abre otra cosa. Medido: el portal del cliente responde por https con certificado válido, y por http redirige a https (301).
   - **La casilla «visible» de los documentos nunca se manda.** Campo nuevo de la configuración, `bloque_de_archivos.campos_que_no_van`: el motor nunca manda esos campos de cada fila, y una casilla que no se manda queda sin marcar. Rapilink declara `visible` en el contrato y en las fotos. Antes, que la cédula quedara a la vista en el portal del cliente dependía de cómo viniera marcada la fila vacía del panel, y eso nunca se midió.
   - **El motivo de un rechazo de SmartOLT se guarda tapado**: correos fuera, números largos fuera.
   - **El actor que llega a la bitácora del motor es el nombre de la persona, no su correo.** Una activación de ONU sin saber quién la pidió no sale.
   - **Al activar y al pedir el enlace viajan solo los datos para reconocer al cliente** (IP, nombre, documento), no la ficha entera.
   - **El campo de una clave nueva en Credenciales vuelve a ser de contraseña** (`type="password"` con `autocomplete="new-password"`). El truco de puntos por estilo no tapaba nada en un navegador sin esa propiedad.
2. **Frontera.**
   - **Un «no se sabe» del contrato o de las fotos ya no termina como «falló».** Si un pedido anterior con el mismo número quedó a medias o cambió, el motor responde «no se sabe» y Django lo manda a «por revisar». Antes el técnico podía reenviar, y la cédula o las fotos subían dos veces.
   - **Las escrituras por el panel web ya no pueden ejecutarse dos veces por vencimiento.** Se dan por vencidas a los 30 minutos (antes 5, y el peor caso medía 6). La sesión ocupada se espera con tope (2 minutos) y, si no se libera, nada sale. Y el interruptor se vuelve a leer ya con la sesión tomada, justo antes de la primera petición.
   - **El actor de las fotos es quien finalizó o quien las reenvió**, no quien firmó.
   - **Una herramienta web «de solo lectura» que reenvía un formulario no carga**, y si llegara igual, el motor no la deja salir.
   - **El enlace de firma está atado al contrato.** El motor verifica que el servicio exista, sea de la empresa y tenga ese usuario antes de pedir nada al panel. Nuevo `campo_usuario` en la búsqueda de clientes por IP.
   - **`/agentes` ya no ofrece como asignables** las herramientas de activar, completar ni las cuatro del panel web. El esquema ya las rechazaba al guardar.

**Lo que queda abierto, a propósito.**
- El tapado de los avisos del panel y del mensaje de una tarea es por patrón: no reconoce un nombre ni una dirección.
- `EFECTOS_EXTERNOS_PERMITIDOS` no vence sola. Solo existe en el entorno local, y se cierra a mano después de cada prueba vigilada.
- Cuánto dura el enlace de firma sigue sin medir.

**VERIFICADO:**
- motor: `test_panel_web`, `test_contrato_del_proveedor`, `test_activar_onu`, `test_alta_de_cliente`, `test_editor_config` y la guarda de arquitectura en verde. Las pruebas nuevas matan sus mutaciones (quitar el filtro de `campos_que_no_van`, entre otras).
- backend: `test_revision_de_seguridad` (11) y `test_contrato_del_proveedor` (34) en verde. En la batería vecina (828 pruebas, SQLite), los 123 fallos son **los mismos** con el código del commit anterior: 94 son `contains lookup is not supported` de SQLite y el resto vienen en cascada de esas mismas pruebas de revisión. Ninguno lo trae este cambio; piden Postgres (CLAUDE.md §6).
- web: credenciales e instalaciones (20) en verde, y `svelte-check` sin errores en la página.
- app: 26 pruebas del contrato en verde (el enlace que no es https no se abre) y `flutter analyze` limpio.
- `test_registro_sin_pii`: la falla de «marcar leído» la provoca `SIN_EFECTOS_EXTERNOS=1` del entorno local. Sin la variable pasa entera (la red está simulada).
- Base local v24: `diferencias_config` dice que la base tiene todo lo que el repo declara.

**NO VERIFICADO:**
- La vista dentro de la app contra el portal real: falta firmar una prueba con la app 1.0.33.
- Que WispHub deje los documentos sin marcar como visibles cuando la casilla no viaja. Es la conducta estándar de un formulario, pero no se ha medido en el portal del cliente.

### 8.45 DECISIÓN — Una IP por contrato vigente la garantiza la base, y las IP libres se leen solas cada N horas (27/11/2026)

**El error que lo originó.** El usuario pidió que las IP disponibles se actualizaran solas cada 5 minutos, y preguntó cómo se evita que, con una lista más vieja, dos técnicos reciban la misma IP. Al revisarlo en el código salieron dos cosas:
- **La lista solo propone candidatas.** La IP se decide al tocar «Confirmar contrato»: se descartan las de otros contratos vigentes, se pregunta en vivo al proveedor (§8.34) y el alta vuelve a mirar antes de crear. Con minutos de diferencia entre dos técnicos no hay repetición: el segundo ve el contrato del primero.
- **Pero esa exclusión era una consulta previa, no una regla.** Dos técnicos que confirman **en los mismos segundos** leen los dos «libre» antes de que cualquiera guarde. Es la carrera que CLAUDE.md §12 dice cerrar «por clave, nunca por un select previo». La frecuencia de la lista no la cambia: cada 5 minutos pasaría igual.

**Medido antes de decidir la frecuencia.**
- Cada lectura de ocupación recorre el catálogo entero del proveedor: páginas de 300, decenas de llamadas seguidas, alrededor de un minuto.
- Cada lectura guarda una versión nueva de la config: 241 KB. El historial de producción tenía 99 versiones en tres meses. Cada 5 minutos serían 288 al día, cerca de 1 GB al mes, y el historial dejaría de servir para saber quién cambió qué.

**Qué se decidió.**
1. **Una IP, un contrato vigente, por empresa, en la base.**
   - Columna nueva `ContratoDeServicio.ip` con la restricción `una_ip_por_contrato_vigente` sobre `(org, ip)`. No cuentan los anulados ni los contratos sin IP.
   - Si al guardar choca, `firmar` toma la siguiente libre, la pregunta en vivo y **rehace los datos firmados, la huella y el PDF** con la IP correcta. El PDF del intento fallido se borra.
   - Hasta 3 reintentos. Después pide «Toca Confirmar contrato de nuevo». Si ya no queda ninguna libre, se firma sin IP, como antes.
   - La IP que manda una app vieja no se cambia sola: se le devuelve «Esa dirección IP ya la eligió otro contrato».
   - La migración 0067 copia la IP de los contratos que ya existen. Si dos vigentes compartieran una, la conserva el más antiguo y avisa cuántos hay, sin nombrar IP. Así la regla se crea siempre y el despliegue no se cae por un dato viejo.
2. **La ocupación se lee sola cada N horas, y lo decide cada empresa.**
   - Campo nuevo `ocupacion_ip_cada_horas` en la config del motor, de 0 a 168. De fábrica 0, que significa solo con el botón.
   - Se elige en Programación, junto a «Leer del proveedor qué IP están tomadas», y se guarda con los rangos.
   - La tarea `campo.tasks.leer_ocupacion_de_ip` corre cada hora en el minuto 20. Pregunta al motor y, si toca, pide la **misma lectura del botón**.
   - Tiene una holgura de 10 minutos, para que «cada 1 hora» no termine leyendo cada dos.
   - Cada empresa va en su propio `try`: una que falla no deja sin lectura a las demás.
   - Rapilink: cada 1 hora. Se pone después del despliegue, porque es un campo nuevo del esquema (DESPLIEGUE.md §2).
3. **Horas y no minutos**, por la medición de arriba. La garantía contra IP repetidas no depende de la frecuencia: la da la regla de la base y la pregunta en vivo al confirmar.

**VERIFICADO:**
- backend:
  - `test_contrato_de_servicio` sección L (6): la base rechaza el repetido y acepta anulado, sin IP u otra empresa; en la carrera, el segundo toma la siguiente y su PDF la dice; la IP de una app vieja se devuelve; tres choques no insisten; sin libres se firma sin IP; la migración copia las IP y un repetido viejo no la tumba. Quitar el reintento las pone en rojo.
  - `test_ip_libres_se_leen_solas` (14): está en el calendario de Celery; cuándo toca, con la holgura (quitarla las pone en rojo); la lectura usa la ruta del botón con el token; una empresa al día no le pega al proveedor; una que falla no frena a las otras.
  - Las 365 pruebas del contrato y la instalación siguen en verde.
  - `test_ciclo_periodico` tiene 1 fallo de SQLite que es igual en el commit anterior.
- motor: `test_rangos_de_ip` sección 8b (la frecuencia se lee y se guarda; el editor rechaza -1, 169, sí/no, texto y decimales sin escribir; el esquema la tiene en 0 de fábrica y con tope), `test_editor_config` y la guarda de arquitectura en verde.
- web: Programación y rangos (58) en verde y `svelte-check` sin errores en esos archivos.
- **Cadena real en local:** la frecuencia se guardó por la ruta del motor sin tocar los rangos. La tarea, en el backend, la leyó con el token y dijo «al día» sin llamar al proveedor. Después se dejó en 0.
- Migración 0067 aplicada en local: 13 contratos, 13 IP copiadas, ninguna repetida.

**NO VERIFICADO:**
- La migración sobre los contratos de producción. Es defensiva ante repetidos, pero no se corrió sobre esa copia.
- Una lectura disparada por la tarea contra el proveedor real. Usa la misma ruta del botón, que ya está probada.

### 8.46 DECISIÓN — Sin solicitud, el contrato de una instalación sale con el cliente escrito en el ticket, no con el cliente de paso (27/11/2026)

**El error que lo originó.** En la primera instalación vigilada en producción (OT #501), el contrato salió con los datos de «MARIO SABANAGRANDE»: el nombre, el teléfono, la dirección y las coordenadas. El usuario lo explicó: en WispHub una instalación nueva **todavía no tiene su cliente**. El ticket se abre sobre un **cliente de paso**, y los datos del cliente de verdad van escritos en la descripción, en la convención de la empresa:

`Instalacion Nueva - Nombre Apellidos | Tel: … | correo | dirección, barrio | GPS: lat, lng | Doc: CC … | Plan: … | Corte: …`

- Cuando la venta entra por el formulario de Dexter, la solicitud crea el ticket y guarda su número (`solicitudes/entrega.py`). La orden la encuentra y el contrato sale bien.
- Cuando una persona abre el ticket a mano en WispHub, que es lo habitual, no había solicitud. El borrador tomaba los datos de la orden, que son los del cliente de paso. La descripción se guardaba en el caso (`Case.description`), pero nada la leía salvo el plan y el corte.

**Qué se decidió.**
1. **`contrato_plan.cliente_del_ticket(orden)`** lee esa línea.
   - Lo que trae etiqueta, por su etiqueta: teléfono, GPS y documento con su tipo.
   - El correo, por la «@».
   - El primer texto sin etiqueta es la dirección, con el barrio después de la última coma.
   - El nombre se parte en nombres y apellidos: con cuatro o más palabras, las dos últimas son apellidos; con tres, la primera es el nombre.
   - Las coordenadas solo valen si son creíbles: dentro de rango y distintas de 0,0.
   - **Sin la línea «Instalación Nueva», devuelve `None` y no adivina nada.**
2. **El borrador** usa, en este orden: la solicitud ligada; si no hay, el cliente escrito en el ticket (`origen: "ticket"`, con las coordenadas del ticket); y si tampoco, la orden, como antes. **Nada del cliente de paso llega al contrato** cuando el ticket trae la línea. El técnico sigue revisando contra la cédula antes de confirmar.
3. «Solicitud N° …» del ticket no se usa: Dexter no numera así sus solicitudes, y no hay con qué buscarla.

**VERIFICADO:**
- `test_contrato_de_servicio` sección M (9):
  - la línea del ticket real se lee campo por campo;
  - las variantes: la de la plataforma con tilde y teléfono con espacios, sin GPS, nombre de tres palabras, dirección sin barrio, GPS 0,0 y fuera de rango;
  - sin la línea no se adivina;
  - la pantalla y la firma por la API salen con el cliente del ticket y nada del de paso;
  - con solicitud ligada manda la solicitud;
  - un ticket sin la línea sigue como antes.
- Desconectar la lectura pone en rojo la prueba de punta a punta.

**Resuelto en la app 1.0.34 (§8.48):** la 1.0.33 mostraba «Sin solicitud» para un contrato que sale del ticket, porque solo distinguía «solicitud». Ahora dice «Del ticket» (`contrato_screen_test`, con el control de «Sin solicitud»).

### 8.47 DECISIÓN — Al aprobar, el precinto del cliente y la marca de la caja van a la ficha del cliente en WispHub (27/11/2026)

**El origen.** El usuario explicó una costumbre de la empresa: al instalar, escriben a mano en la ficha del cliente en WispHub el precinto que se le pone al cliente, en **«Usuario Antena»**, y la marca de la caja, en **«Password Antena»** (por ejemplo «CTO 3 VILLA VALENTINA»). Si la caja no tiene marca, escriben «CAJA NO MARCADA». En la app, el técnico ya anotaba el precinto; la caja era un «Número de la caja» opcional, sin forma de decir que no tiene marca.

**Medido antes de construir, solo leyendo, en un cliente real:** `usuario_cpe` traía 4 dígitos y `password_cpe` 21 caracteres con letras. El usuario lo comparó con el panel: «9308» en «Usuario Antena» y «CTO 3 VILLA VALENTINA» en «Password Antena». Son esos campos.

**Qué se decidió.**
1. **Plantilla: una marca genérica, `al_proveedor`.**
   - Dice qué es un dato: `precinto_del_cliente` y `marca_de_la_caja` van en datos de texto; `caja_marcada` va en una selección que tiene que incluir «No».
   - Cada marca, una sola vez por plantilla. Se conserva al abrir y volver a publicar (`leer_definicion`), como la cámara y el costo.
   - Cada empresa marca cuál de sus datos es cada cosa.
2. **Al aprobar** (`instalacion.lo_que_va_al_proveedor`), junto con el serial:
   - viajan el precinto y la marca de la caja;
   - si el técnico respondió **«No»** a la caja marcada, viaja `caja_sin_marca` y **no** la marca: lo que dijo manda sobre una marca escrita por error.
3. **Motor** (`ParametrosDeCompletar`):
   - `campos` acepta además `precinto_del_cliente` y `marca_de_la_caja`, y la config dice a qué campo del proveedor va cada uno.
   - `texto_caja_sin_marca` es la costumbre de la empresa para la caja sin marca; sin ese texto no se escribe nada.
   - La comprobación lee el campo sin importar mayúsculas: el mismo dato vuelve como `password_cpe` o `PASSWORD_CPE` según la respuesta.
   - Rapilink: `usuario_cpe`, `password_cpe` y «CAJA NO MARCADA».
4. **La plantilla de Rapilink** suma «¿La caja está marcada?» (Sí/No, obligatoria) y renombra «Número de la caja» a «Marca de la caja», con su ayuda.
5. **De paso:** la tarjeta de «Por activar» muestra el nombre del cliente del contrato y no el del cliente de paso (en la OT-501 decía «MARIO SABANAGRANDE»).

**VERIFICADO:**
- motor: `test_completar_cliente` sección 5.
  - El precinto y la marca se escriben y se confirman leyendo, sin espacios de más.
  - Con la caja sin marca va «CAJA NO MARCADA», aunque haya una marca escrita; sin texto declarado no se escribe nada.
  - La lectura con la clave en mayúsculas igual confirma.
  - El esquema y la ruta rechazan lo malo.
  - Quitar la regla de «sin marca» o leer distinguiendo mayúsculas pone las pruebas en rojo.
- backend: `test_precinto_y_caja_al_proveedor` (12).
  - Las marcas se componen, vuelven al editar y rechazan lo inválido.
  - Qué viaja en cada caso; la cadena de la orden al pedido al motor.
  - La tarjeta de «Por activar».
  - Quitar la regla del «No» la pone en rojo.
- Guarda de arquitectura, editor, alta y completar en verde. Config local v27 y plantilla local v12.

**NO VERIFICADO:** la escritura real en WispHub de `usuario_cpe` y `password_cpe`. El cliente de prueba se borró; se mide con la próxima instalación vigilada.

**CORREGIDO EL MISMO DÍA (27/11/2026, tarde) — esta sección rompió la creación de instalaciones.**
- **Qué pasó.** El precinto y la caja se agregaron a `instalacion.costo_y_serial`, que también usa el **alta como instalación**. La ruta del motor que crea al cliente acepta una lista cerrada de datos y rechazó el pedido entero con 400.
- **Alcance.** «¿La caja está marcada?» se responde antes del contrato, así que **toda instalación nueva fallaba al confirmar el contrato**.
- **Cómo se vio.** En la prueba vigilada de la OT-502:
  - 13 rechazos iguales en 6 minutos;
  - el contrato quedó «por revisar» como si el pedido hubiera podido salir;
  - el motor no anotó ninguna escritura y no se creó nada en WispHub.
- **Por qué no se vio antes.** La prueba de la sección C cubría solo el completar.
- **Arreglo:**
  - `costo_y_serial` vuelve a dar solo el costo y el serial; el precinto y la caja van solo al completar (`valores_para_completar`);
  - un 4xx sin «estado» del motor (su validación de entrada) deja el alta **fallida** con el motivo, sin reintentos, porque se sabe que no salió nada;
  - un 5xx, un 408 o un pedido que ya pudo haber salido siguen siendo «no se sabe».
- **Pruebas:**
  - `test_precinto_y_caja_al_proveedor` E1: el alta como instalación solo lleva lo que acepta la ruta del motor. Volver a poner el precinto en `costo_y_serial` la pone en rojo.
  - `test_alta_en_el_isp` sección I: el 400 queda fallido; el 5xx y el 408 siguen como antes; un 400 después de un pedido que pudo salir no lo da por fallido.
  - 117 en verde entre alta, precinto, costo y serial, instalación validada y contrato del proveedor.

### 8.48 DECISIÓN — «Enviar a validación» y «Finalizar trabajo»: el servidor dice qué orden revisa una persona (27/11/2026)

**El origen.** En la OT-501, la primera instalación vigilada en producción, todo salió bien hasta la aprobación: la orden quedó aprobada y el cliente activo. Pero **la orden nunca se cerró y el ticket de WispHub tampoco**. La causa: la app mostraba el recuadro para entregar solo si el **código** de la plantilla contenía «instalacion», y en Rapilink la plantilla de instalaciones se llama `traslado_servicio`. El técnico nunca vio el botón. Además, el usuario pidió nombrar los dos pasos:

> «el técnico termina y debe haber un botón de mandar a validar, pasar a validación, y si confirman que está bien finaliza el trabajo»

**Qué se decidió.**
1. **Lo decide el servidor.** El detalle de la orden trae `tipo.valida_una_persona` (`campo/serializers._valida_una_persona`).
   - Es verdadero si la empresa tiene encendido `validar_antes_de_activar` y la orden lleva contrato: labor «instalacion», o ya tiene un contrato vigente.
   - No exige el contrato, porque la app lo pregunta **antes** de firmar, para nombrar el botón del final.
   - Si no se puede saber, dice que no: el dato no puede tumbar el detalle de la orden. La entrega igual la decide el servidor al confirmarla (`InstalacionEntregadaView`).
2. **La app lo guarda** en la v32 de su base local (`valida_una_persona`, 1/0), para usarlo sin señal.
   - Una orden bajada antes no lo trae hasta que se vuelva a leer; mientras tanto vale `llevaContrato`.
   - El listado no lo borra.
3. **Los botones.**
   - **Al terminar:** «Enviar a validación», en lugar de «Finalizar». También cambian el resumen («Antes de enviar a validación, revisá» / «Está bien, enviar») y el aviso: «Enviada a validación … cuando quede activa te avisamos para que valides el servicio, lo entregues y toques «Finalizar trabajo»». La transición es la misma de siempre.
   - **Aprobada:** «Finalizar trabajo», en lugar de «Servicio validado y entregado». Cierra la orden y el ticket, como antes.
   - El aviso al teléfono al aprobar nombra ese botón.
   - Una empresa sin la validación no ve ningún cambio.
4. **De paso:** el contrato que sale del ticket dice «Del ticket» y no «Sin solicitud» (§8.46).

**VERIFICADO:**
- backend: `test_valida_una_persona` (5):
  - el detalle con el código de producción y sin contrato todavía dice que sí;
  - una empresa sin la validación dice que no;
  - un correctivo dice que no, salvo que ya tenga contrato;
  - si la lectura falla, dice que no y el detalle no se cae;
  - el aviso nombra «Finalizar trabajo».
- backend: `test_instalacion_validada` y `test_precinto_y_caja_al_proveedor` siguen en verde (41 en total).
- backend, la batería completa de `campo` (SQLite): fallan las mismas 271 pruebas con y sin este cambio (se corrieron las dos veces y se compararon una por una); todas son de SQLite: la búsqueda `contains`, `hashtext` y las de concurrencia. Ninguna nueva.
- app: 1.519 pruebas en verde (1 omitida, como antes), entre ellas:
  - `como_se_cierra_test`: el dato del servidor manda sobre el código de la plantilla; sin el dato vale la labor.
  - `fuente_de_ejecucion_real_test` sección 4: la cadena detalle → base local → pantalla, y el listado no lo borra.
  - `instalacion_en_la_ejecucion_test`: «Enviar a validación» y el aviso con el botón que sigue. El control con «Finalizar». A 360 px, con la letra Inter del teléfono y al 130 %, el botón no se corta; un texto más largo puesto a propósito sí la pone en rojo.
  - `entrega_de_la_instalacion_test`: «Finalizar trabajo».
  - `contrato_screen_test`: «Del ticket», con el control de «Sin solicitud».
- APK 1.0.34 compilada y firmada con la llave de siempre (SHA-1 `6ed4b600…79cf`).

**NO VERIFICADO:** el recorrido completo en un teléfono con la 1.0.34: enviar a validación, aprobar en Dexter, finalizar el trabajo y ver cerrados la orden y el ticket de WispHub. Se mide en la próxima instalación vigilada.

### 8.49 DECISIÓN — Al activar la ONU, SmartOLT recibe el ancho de banda del plan; la empresa elige el perfil de cada plan (27/11/2026)

**El origen.** El usuario: «en SmartOLT también hay que ponerle el ancho de banda de descarga y carga». Hasta hoy «Activar ONU» autorizaba con zona, VLAN y nombre, sin perfil de velocidad, igual que lo hacía la oficina a mano.

**Medido antes de construir, solo leyendo (skill `smartolt-api`):**
- SmartOLT tiene 39 perfiles con su velocidad en kbps, por sentido y clase (internet o TV).
- Algunos existen en un solo sentido: 500 y 700 solo de bajada, 250 solo de subida, y no hay subida de 350.
- La autorización acepta los dos perfiles en la misma llamada (`download_speed_profile_name`, `upload_speed_profile_name`).
- WispHub trae la velocidad de cada plan en su detalle: ELITE 700/350, ULTRA 500/250, FAMILIA 200/100, HOGAR 100/50, 200MB SV 210/114, 150MB_SB 156/78.

**Qué se decidió.**
1. **La tabla es de la empresa.** En Programación → El contrato de instalación, cada plan que se vende tiene su perfil de bajada y su perfil de subida (`ConfiguracionDeContrato.perfiles_de_velocidad`).
   - Sugerido: el perfil más chico que alcanza la velocidad del plan. El usuario aprobó la tabla que sale de esa regla; ELITE sube con `PLAN_1000MB` porque no hay uno de 350.
   - La tabla solo se muestra, y solo viaja al guardar, si se pudo leer la lista de SmartOLT. Así un guardado sin la tabla en pantalla no la borra.
   - Un plan guardado que ya no se vende sigue a la vista.
2. **Al pedir la activación** salen los perfiles del plan del contrato, y quedan anotados en el pedido.
   - Tabla vacía: se autoriza sin perfil, como hasta hoy.
   - Tabla cargada y el plan sin su fila: **no se activa** y lo dice. Quedaría con el perfil por defecto, que no es el que el cliente paga.
3. **El motor comprueba antes de escribir** que cada perfil exista en SmartOLT en ese sentido y en la clase de internet.
   - Si no existe, no sale (`datos_invalidos`). Si la lista no se puede leer, tampoco (`no_se_pudo_comprobar`).
   - No se midió qué hace SmartOLT con un nombre que no existe, así que no se confía en que lo rechace.
   - Marca nueva `lista_perfiles_de_velocidad` (solo lectura, de ningún agente, no invocable por un servicio) y `ParametrosDeOnu.perfiles` dice cómo se lee la lista.
4. **La sincronización de precios guarda también la subida** de cada plan (`PrecioDePlan.subida`): de ahí sale la sugerencia.

**VERIFICADO:**
- motor: `test_activar_onu` secciones 7, 7b y 7c, con los 39 perfiles reales.
  - Los dos perfiles viajan con los nombres del proveedor, y la lista se lee antes del interruptor.
  - No salen: un perfil que no existe, uno que existe solo en el otro sentido, uno de TV, uno con forma rara, ni nada si la lista falla o llega rara.
  - La sugerencia reproduce la tabla aprobada, plan por plan.
  - Quitar la comprobación de «existe» pone 3 pruebas en rojo.
  - `test_editor_config`, `test_precios_herramientas` y la guarda de arquitectura en verde.
- backend: `test_ancho_de_banda_del_plan` (12), junto con `test_activacion_onu` y `test_ubicacion_de_la_onu`: 39 en verde.
  - La tabla se valida, una fila vacía se descarta, y un guardado sin la tabla no la borra.
  - Un plan sin su fila no se activa.
  - Viajan los perfiles con los que se pidió, aunque la tabla cambie después.
- web: `perfiles-de-velocidad.test.js`, `contrato.test.js` y `page-server.test.js` (70). Ningún error de tipos en los archivos tocados; los 256 que hay están en otros 73 archivos.
- **De punta a punta en local, contra SmartOLT y WispHub de verdad (solo lectura):** la ruta nueva leyó 19 perfiles de bajada y 18 de subida. Después de sincronizar los precios (51 planes, todos con subida), sugirió exactamente la tabla aprobada para los 6 planes.

**Corregido el mismo día, al cargarla en producción.** La tabla quedó guardada con ELITE subiendo con `PLAN_300MB` (el sugerido era `PLAN_1000MB`). Después, un cambio a `PLAN_1000MB` no se guardó: la hora del último guardado no cambió.
- Causas probables:
  - el «Guardar» del formulario queda debajo de las condiciones, con otros «Guardar» de otras secciones en medio;
  - al recargar, el navegador volvía a poner en las listas lo que tenían antes.
- Arreglo:
  - un «Guardar» justo debajo de la tabla (el mismo formulario);
  - `autocomplete="off"` en el formulario del contrato;
  - el mensaje al guardar dice cuántos planes quedaron con perfil (`page-server.test.js`).
- Con el botón nuevo, el cambio sí se guardó, pero quedó `PLAN_100MB`: a simple vista se confunde con `PLAN_1000MB`.
  - Se corrigió por comando, por la misma vista que la pantalla, después de probarlo en local.
  - La lista ahora muestra cada perfil con su velocidad («PLAN_1000MB — 1013 megas») y marca el sugerido de ese plan.
  - La fila avisa en rojo, mientras se elige, si el perfil queda por debajo de lo que paga el cliente (`TablaDeAnchoDeBanda.svelte`; `TablaDeAnchoDeBanda.test.js` dibuja la fila de ELITE con `PLAN_100MB` y ve el aviso).

**NO VERIFICADO:**
- Una autorización real con perfiles: que SmartOLT los aplique. Se mira en la ficha de la ONU después de la próxima instalación vigilada.
- En producción falta, después del despliegue:
  - cargar la herramienta y los campos en la config del motor (con ensayo antes);
  - sincronizar los precios para que tengan la subida;
  - guardar la tabla en Programación.

### 8.50 DECISIÓN — Una instalación que no quedó creada en el proveedor avisa, se ve en Instalaciones y se destraba con un botón (27/11/2026)

**El origen.** En la prueba vigilada de la OT-502 la creación en WispHub quedó «por revisar» (ver la corrección de §8.47). Para destrabarla había que tocar «No quedó creado» y volver a pedirla. Esos botones vivían **solo en la tarjeta de una solicitud**, y la OT-502 salió de un ticket: su contrato no tiene solicitud. Sin botón, la única salida era un comando. El usuario:

> «cuando se vuelva a presentar, ¿toca volver a ejecutar un comando? Que reporte este error y el encargado revise, y con un botón permita volver a crear»

**Qué se decidió.**
1. **Instalaciones → Por activar** muestra todos los contratos firmados cuya creación en el proveedor quedó **fallida** o **por revisar**, con o sin solicitud (`InstalacionesPorActivarView` → `trabadas`).
   - **Por revisar:** «Sí quedó: es este número» o «No quedó creado».
   - **Fallida:** el motivo y «Volver a crear».
   - Son las mismas vistas y reglas que ya existían; cambia dónde se ven.
2. **Aviso a la oficina** (`avisos.avisar_alta_trabada`), por sus canales, como el pedido de material.
   - Sale al entrar a fallida o por revisar, una vez por pedido.
   - Lleva la OT y lo que pasó, sin datos del cliente.
   - No sale cuando una persona dice «No quedó creado».
   - Si el aviso falla, el contrato queda igual.

**VERIFICADO:**
- backend: `test_alta_trabada` (6):
  - un contrato sin solicitud por revisar aparece, con lo que se puede hacer;
  - el fallido se puede volver a crear, y uno ya creado sale de la lista;
  - un técnico no ve la lista;
  - el aviso sale una vez, sin el nombre ni el documento, y no por el «No quedó creado» de una persona;
  - si el aviso falla, el alta no se rompe.
- 66 en verde, junto con `test_alta_en_el_isp` y `test_instalacion_validada`.
- web: `page-server.test.js` (la carga trae las trabadas; los dos botones funcionan sin solicitud) y `trabadas-render.test.js` (la página dibuja la OT-502 con «No quedó creado», y la fallida con «Volver a crear»). 21 en verde y ningún error de tipos.

**NO VERIFICADO:** que el aviso llegue de verdad a los canales de la oficina en producción. Depende de que la empresa tenga un canal de avisos encendido, igual que el de pedidos de material.

### 8.51 DECISIÓN — El material y el cierre de una instalación validada van después de aprobar, y la cierra el técnico (27/11/2026)

**La prueba vigilada de la OT-502 (27/11/2026, en producción, de punta a punta).** El contrato salió «Del ticket». Después del arreglo de §8.47 se hicieron, en orden:
- la creación de la instalación y el contrato de WispHub;
- la activación de la ONU con el ancho de banda del plan: SmartOLT quedó con `PLAN_500MB`/`PLAN_250MB` para ULTRA, leído en vivo, lo que verifica §8.49;
- «Enviar a validación» y las fotos;
- la aprobación: activó el servicio y completó la ficha. El precinto quedó en «Usuario Antena» y la caja en «Password Antena», confirmado por el usuario en WispHub, lo que verifica §8.47;
- «Finalizar trabajo»: cerró el ticket (`cerrar_ticket_operativo`, 19:09:53), lo que verifica §8.48.

**Lo que mostró la prueba.** El usuario:
- La orden, enviada a validación, aparecía **cerrada** en la app: el estado `completada_campo` se clasificaba como terminado, en «Finalizadas».
- En Programación salía «Lista para cerrar» con un botón «Cerrar» para la oficina. Ese cierre **no toca el proveedor**: el ticket quedaba abierto y el técnico ya no podía finalizarla.
- «Seria mejor habilitar otro paso más, que es donde se registra material y cierre». Decidió que va **después de aprobar**.

**Qué se decidió.**
1. **«Enviar a validación» no pide el material ni el reporte de cierre**, solo el resumen sin las declaraciones del cierre. La transición es la misma.
2. **Después de aprobar, «Material y cierre»** (app 1.0.35, `EjecucionScreen(soloMaterialYCierre: true)`):
   - muestra solo el material; los datos y las fotos ya aprobados no se muestran ni se tocan;
   - guarda el reporte de cierre con las declaraciones (servicio funcionando) y no cambia el estado de la orden.
   - Después, «Finalizar trabajo» sube primero lo que esté en la cola y cierra.
3. **El servidor no deja finalizar sin el reporte de cierre de esta vuelta** (`InstalacionEntregadaView`, 409 con qué hacer). La nota que cierra el ticket lleva el reporte y el material (`resumen_de`).
4. **La app no la da por terminada antes de tiempo.** Una instalación que valida una persona y no se finalizó va en «En proceso», con la etiqueta «En validación» o «Aprobada · falta finalizar» (`TrabajoVista.faltaFinalizar`). Cuenta como del técnico cuando está aprobada.
5. **La oficina no la cierra.** El «Cerrar» de Programación devuelve 409 `LA_CIERRA_EL_TECNICO` para estas instalaciones. La tarjeta dice «Falta que el técnico finalice» en vez de «Lista para cerrar / Cerrar» (`dia_publicado.la_cierra_el_tecnico`). Además muestra el cliente del contrato, no el de paso.
6. **La revisión que ve quien aprueba** no marca como falta el reporte ni el material antes de aprobar: dice que se piden al finalizar (`revision_del_cierre._reporte_y_material`).

**VERIFICADO:**
- backend: `test_cierre_despues_de_aprobar` (8):
  - sin el reporte de esta vuelta no se finaliza, y uno de una vuelta anterior no cuenta;
  - con él se cierra, y la nota lleva el material;
  - la oficina no cierra estas instalaciones, y sin la validación de una persona sí;
  - la regla de los dos puntos de la revisión.
- `test_instalacion_validada` ajustado: la entrega ahora lleva el cierre.
- Las suites de Programación, despacho y cerradas: 126 en verde. Las 9 que fallan ya fallaban antes de hoy, porque la base de pruebas es SQLite.
- web: `filas-de-ordenes.test.js` («Falta que el técnico finalice») más las de Programación (67).
- app: 1.524 en verde, entre ellas:
  - la que falta finalizar no es terminada, no va a «Finalizadas» y cuenta como del técnico al aprobarse;
  - «Enviar a validación» no manda el cierre ni pregunta por el material;
  - «Material y cierre» guarda el reporte sin cambiar el estado;
  - el recuadro abre «Material y cierre» y sube la cola antes de finalizar.
- APK 1.0.35 firmada con la llave de siempre.

**NO VERIFICADO:** el recorrido nuevo con la 1.0.35 en un teléfono: enviar sin cierre, aprobar, «Material y cierre», finalizar. Va en la próxima instalación vigilada.

**Verificado después (28/11/2026, OT-510, en producción).** Los eventos salieron en el orden nuevo:
- completada sin reporte de cierre, 09:00:15;
- aprobada, 09:01:12;
- reporte de cierre («Material y cierre»), 09:02:40;
- orden cerrada, 09:02:48;
- ticket del proveedor cerrado, 09:02:49.

La nota de cierre llevó el material. El punto 3 cambió ese mismo día: ver §8.52.

### 8.52 DECISIÓN — Las notas al ticket del proveedor van con una viñeta por dato, y la de cierre lleva solo el material (28/11/2026)

**Qué mostró el ticket de la OT-510.** El usuario, viendo el ticket en WispHub: «que la respuesta pueda salir formateada, por ejemplo el material uno debajo del otro con su cantidad y serial o precinto, y los checklist igual». Y: «divide las respuestas: el proceso, y el material en otra».

Había dos problemas:
- **Todo en un renglón.** El material iba en el formato del ticket escrito a mano (decisión del 06/11/2026: el nombre en un renglón y la cantidad en el siguiente). En el panel salía «ONU CATV 1 TENSOR 2», sin saber qué número era de qué.
- **El proceso se repetía.** Desde §8.51 la nota de cierre llevaba el reporte entero, que ya había llegado al ticket con «Enviar a validación».

**Qué se midió antes de decidir** (dos respuestas vigiladas en el ticket de la OT-510, con el mismo estado y prioridad que ya tenía):
- Con `<br>` entre renglones: **400 «Se detectó contenido HTML no permitido.»** No escribió nada. La primera idea era convertir los saltos en `<br>` desde el motor. Se habría rechazado cada nota de Dexter, y se descartó.
- Con saltos de línea (`\r\n`): **201**. WispHub los guarda (vienen en el eco), pero **el panel muestra todo en un solo renglón**. La viñeta «• » sí se ve, y separa un dato del otro.

El detalle quedó en la skill `wisphub-api`.

**Qué se decidió.**
1. **Una viñeta por dato** en la nota del proceso: «• Título: valor» (`cierre_en_isp.resumen_de`). Incluye las respuestas de la lista de chequeo («Hecho» / «No aplica») y el final «• Evidencias en Dexter: N.». El guion de antes («- ») sigue fuera.
2. **El material, uno por viñeta, con su cantidad y su serie:** «• ONU CATV: 1 (serie …)» (`_material_consumido`), bajo el rótulo «MATERIAL Y CANTIDAD».
3. **La nota de cierre de una instalación validada lleva solo el material** (`cierre_en_isp.material_de`, en `InstalacionEntregadaView`): «Instalación validada, activada y entregada al cliente.» más el bloque de material. El proceso ya llegó con «Enviar a validación». Si no hay material, va solo la frase.
4. **«(sigue en Dexter)» solo si de verdad queda otro dato.** La instalación de Rapilink tiene justo 15 preguntas, el tope (`MAX_LINEAS`), y la nota terminaba avisando que seguía sin que siguiera nada.

Los saltos de línea se siguen mandando: no estorban, y el texto se lee bien en Dexter y donde sí se respetan. El motor no cambió: el formato es de quien arma el texto.

**VERIFICADO:**
- backend:
  - `test_cierre_despues_de_aprobar`: la nota de cierre es exactamente la frase más el material y no repite el proceso; el material va uno por renglón con su serie; sin material no hay bloque;
  - `test_cierre_ticket_al_validar`: cada dato con su viñeta y sin guion; «sigue en Dexter» con 15 datos no aparece y con 16 sí;
  - mutación: quitando la viñeta, las 3 pruebas fallan;
  - las 10 suites de las notas al ticket: 138 en verde. Las 33 que fallan ya estaban en la lista de fallas conocidas (SQLite).

**NO VERIFICADO:** cómo se ve una nota real con viñetas en el panel de WispHub. Va en la próxima instalación vigilada.

**Verificado en producción (05/12/2026)**, leyendo en WispHub la forma de las respuestas, sin sus valores:
- Ticket de la OT-610: el reporte trae 12 datos con viñeta y ningún guion.
- Ticket de la OT-609: la nota de cierre trae solo el material, uno por viñeta (10 materiales).

**Y una corrección.** En la OT-609 el reporte también llevaba el material, así que quedó dos veces en el ticket. El teléfono sincronizó el material a las 10:18:55, 31 s antes de enviarla a validación (10:19:26). La nota del proceso lo encontró cargado y lo puso, y la de cierre lo repitió.

Desde ese día, en una instalación que valida una persona **la nota del proceso nunca lleva el material**, aunque ya esté cargado; va solo en la de cierre (`cierre_en_isp.material_va_en_el_cierre`). Ante la duda, si no se puede saber, el material se queda en la nota del proceso: repetirlo es menos malo que perderlo.

Verificado:
- `test_cierre_despues_de_aprobar` sección E: sin la validación de una persona sigue en el proceso, y ante la duda también;
- la mutación (el proceso siempre con material) hace fallar la prueba.

**Renglones de verdad: no se puede por la API, y se le pide a WispHub (05/12/2026).** El usuario, viendo la nota de cierre de la OT-610 en un solo renglón: «quiero que la respuesta salga así», un material debajo del otro. Se midió en el ticket 101474, con su permiso:
- `<p>` por renglón, que es lo que guarda el propio editor de WispHub: **400** «contenido HTML no permitido».
- El separador de renglón de Unicode (U+2028): se guarda, pero **el panel lo muestra como un espacio**.

Las respuestas escritas a mano salen en renglones porque el panel las guarda con `<p>`, y eso la API no lo deja entrar.

El usuario eligió pedirle a WispHub que su panel muestre los saltos de línea de la API. No se adjunta una imagen ni se manda una respuesta por material. Dexter sigue mandando los saltos, así que el día que WispHub lo cambie salen solos. Detalle en la skill `wisphub-api`.

**Verificado después (28/11/2026):** la plantilla v8 de las fotos de la instalación quedó publicada en producción. Tiene 11 fotos, 4 privadas, y las instrucciones de la «Guía Fotográfica de Evidencias FTTH».
- Sale «Dónde queda el equipo», que repetía «ONU instalada».
- Entran «Entrada de la fibra» y «Foto del titular con la cédula» (privada).

Las 71 órdenes abiertas pasaron a la v8 con `repuntar_plantilla`; ninguna estaba empezada. Es dato de la empresa, no código: no hay commit.

### 8.53 DECISIÓN — El resumen de una conversación se hace o se actualiza con un botón, y queda dicho cuándo y quién (01/12/2026)

**El origen.** El usuario, con una conversación de agosto abierta en la bandeja: *«este no me parece un resumen que sea entendido»*. No lo era. La franja «Por qué llegó acá» mostraba **«Hola»** como lo que quería el cliente, los nombres internos de las herramientas («ping cliente», «consultar mi servicio») y el último mensaje del asistente entero. Esa conversación no tenía resumen: el evaluador escribe `resumen` y `siguiente_paso` al escalar recién desde el 06/09/2026, y la pantalla, cuando falta, junta piezas para no dejar la franja vacía. Después pidió dos cosas más: que el mismo botón sirva para **actualizar** un resumen que ya existe, y *«que se guarde registro de cuándo fue la última que se preparó resumen»*.

**Qué se decidió.**

1. **Un botón en la franja**: «Hacer el resumen» si no hay, «Actualizar el resumen» si ya hay. La IA lee el chat (los últimos 60 mensajes, por la misma regla del historial del modelo: sin notas internas) y los nombres de las herramientas con su resultado, y escribe los **mismos dos campos** que escribe el evaluador al escalar. Una conversación vieja queda igual que una nueva (`nucleo/seguimiento/resumen.py::redactar_para_el_equipo`, ruta `POST /conversaciones/<id>/resumen`).
2. **El texto lo escribe el modelo, nunca el pedido**, y lo firma quien tocó el botón, con el autor de la sesión.
3. **El anterior no se pierde**: queda como nota interna firmada, **en la misma transacción** que el nuevo. O quedan los dos o ninguno. Si sale el mismo texto, no deja nota.
4. **No se pisa un cambio**: entre leer y escribir pasa la llamada al modelo. Si mientras tanto la conversación escaló o alguien más tocó el botón, contesta 409 y lo dice.
5. **Cuándo y quién** (`supabase/202612011200_cuando_se_resumio.sql`): `resumen_en`, `resumen_por` y `resumen_origen` (`persona`, `escalada`, `inactividad`). Se sellan en los **tres** caminos que escriben el resumen, y en la escalada y el cierre solo cuando el texto cambia. La franja dice «Preparado hace 2 h por Ana» o «Lo escribió la IA al pasar el caso», y **avisa si el cliente escribió después**. Lo anterior al 01/12 dice «Sin registro de cuándo se preparó»: no se inventa una hora.
6. **Se puede aplicar después del deploy**: el motor pregunta si las columnas existen (recuerda el «no» un minuto). Sin la migración el botón anda igual, sin la hora.
7. **La pantalla**: el rótulo pasa de «Qué quiere» a «Resumen»; «Le prometimos» se corta en dos renglones con «ver más»; con resumen en palabras, la lista de herramientas baja al final. El botón se ve también con la franja recogida.
8. **Cuenta en el gasto del día**: cada toque es una llamada que se paga, y abre su propio acumulador porque no corre dentro de un turno.

**Lo que encontró la auditoría independiente antes de integrar, y quedó corregido.**

| Hallazgo | Qué se hizo |
|---|---|
| En una conversación **sin escalar**, el botón escribía el «próximo paso», y el barrido de inactividad de la IA saltea las que lo tienen: quedaba abierta para siempre | El próximo paso se guarda solo si la conversación escaló |
| Al cerrar por inactividad se reusa el resumen que haya; si el cliente siguió escribiendo después, el modelo recibía un resumen viejo al volver el cliente. **Ya le pasaba al de la escalada** | Con la hora se sabe: si hubo mensajes después, se redacta de nuevo, y el anterior queda de respaldo |
| La instrucción pedía lecturas de sistemas («el equipo respondía»), que la regla de `resumen.py` prohíbe por el incidente del 18/08 | La instrucción pide qué se hizo, no qué marcaba |
| La prueba de la ruta seguía en verde si se releía el resumen **después** de que contesta el modelo | Prueba nueva: la conversación escala mientras el modelo escribe, con un compare-and-set real. La mutación muere |
| Con la franja recogida, el botón no se veía, y el pie dentro del `<dl>` era HTML inválido | Fuera de la lista y visible recogida |

Y el revisor de PII: sin bloqueantes. El camino manda al modelo **menos** que el evaluador (el chat y los nombres de herramientas, sin sus respuestas) y no abre ningún tercero ni log nuevo.

**Límites que quedan, a propósito.**

- **El texto del resumen no pasa por la redacción por patrón** antes de guardarse, igual que el del evaluador y el del cierre. Si el modelo copia una cédula pese a la instrucción, queda en el resumen y vuelve al modelo cuando el cliente regresa. Cerrarlo es aplicar `redaccion.py` en los tres caminos a la vez, y eso borraría también un teléfono que el cliente dio a propósito. Es una decisión de producto, no de este bloque.
- Si la conversación vuelve a escalar, la escalada reemplaza el resumen de la persona **sin** dejar nota (el sello sí lo dice).
- Un sondeo del detalle que ya iba en camino puede mostrar el resumen viejo unos segundos después de tocar el botón.
- Que el resumen de la IA sea **bueno** no lo mide ninguna prueba: se mide mirándolo en conversaciones reales.

**VERIFICADO (01/12/2026):**
  - `tests/test_resumen_a_pedido.py` (sin base): la función, la ruta y el compare-and-set real con la conversación escalando mientras el modelo escribe. Mutación «releer después del modelo»: muere;
  - `tests/test_resumen_a_pedido_base.py` contra PostgreSQL real (pgvector 17, base armada por el ledger): 31/31. Mutación «el próximo paso se escribe aunque no haya escalado»: muere;
  - frontend: 83/83 en los directorios tocados (la franja, el texto de quién y cuándo, el proxy);
  - `test_nucleo_sin_tenants` y `test_timeouts_modelo`: en verde.

**NO VERIFICADO:** tres mutaciones de la base (vigencia, nota con el mismo texto, el «solo si no cambió») y las diez del frontend: Docker se colgó a mitad de la tanda y el armado no terminó, así que no midieron nada — no cuentan como muertas. Tampoco: la franja en un navegador, que la migración esté aplicada en producción, y la calidad del resumen en conversaciones reales.

### 8.54 DECISIÓN — El resumen dice qué poner, exacto, y la franja deja de listar lo que hizo la IA (01/12/2026)

**El origen.** El mismo día del §8.53, con el resumen de un cambio de clave delante: *«en el resumen, qué hizo la IA no debe ir ahí porque ya se tiene ese registro en Proceso, y el resumen debe indicar qué poner: por ejemplo, si es cambio de contraseña, indicar cuál es el cambio para que no tenga que buscar entre el chat»*. El «Qué falta» decía «Aplicar el cambio de clave WiFi registrado»: quien lo aplica tenía que ir al chat a buscar la clave.

**Qué se decidió.**

1. **«Qué falta» lleva el valor nuevo exacto, entre comillas.** Por dos caminos:
   - **Al escalar por un pedido tomado** (`escalar_al_completar`), el próximo paso empieza por el pedido que armó el **código** de la herramienta (`resumen_desde`), por ejemplo `Cambiar la clave a "MiCasa2026$"`. Ese texto ya existía y ya iba al ticket del proveedor; el evaluador lo parafraseaba y perdía el valor (`resumen.paso_con_el_pedido`). No es el relleno que prohíbe `tests/test_relevo_escalada.py` §3: es lo que hay que aplicar.
   - **Con el botón**, el modelo copia el valor del chat. Como una letra cambiada es una clave que no anda, **el código comprueba cada valor entre comillas contra el chat**, y si no está tal cual lo reemplaza por «(ver el chat: no se pudo copiar exacto)». Un hueco que manda al chat es mejor que un valor que parece exacto y no lo es. El tope de caracteres no corta un valor por la mitad (`solo_valores_del_chat`, `_recortar`).
2. **Se copia solo el valor nuevo.** La instrucción sigue prohibiendo documento, dirección y la clave actual.
3. **La franja deja de listar «Qué hizo la IA».** Es la misma traza que muestra la pestaña Proceso, paso por paso; en la franja eran cinco renglones con nombres internos encima de lo que hay que hacer.

**Y un error del §8.53 que se desplegó y se corrige acá.** La franja contaba la cita del primer mensaje como si fuera un resumen: una conversación sin resumen decía «Actualizar el resumen» y «Sin registro de cuándo se preparó». No fue un error de diseño: una rotura a propósito para probar las pruebas (la mutación F1) se aplicó sobre el worktree, Docker se colgó en el medio, la tarea se detuvo sin restaurar el archivo, y entró en el commit. La prueba que la detecta existía y estaba en verde porque corrió antes. Desde hoy las mutaciones se hacen sobre una copia, nunca sobre el árbol que se commitea.

**Límites que quedan.**

- Que el modelo no copie la clave **actual** depende de la instrucción. El código comprueba que el valor esté en el chat, no cuál de los dos es; la clave actual también está en el chat.
- La clave nueva queda escrita en `escalada_siguiente_paso`, que leen la bandeja, el encabezado del caso y la app de técnicos. Es el destino correcto para quien la aplica, y el mismo texto ya iba al ticket del proveedor.
- **Revisor de PII, 01/12/2026: sin bloqueantes.** El destino nuevo real es la **orden de trabajo y el teléfono del técnico**: `escalada_siguiente_paso` se congela en la orden (`campo/services/despacho.py`) y la app la guarda en su base local. Antes la clave llegaba ahí solo a veces; ahora llega siempre que un cambio de WiFi termina en una orden, **y sigue guardada después de aplicada**. Si eso no se acepta, el cambio es borrar `dexter.siguiente_paso` de la orden al cerrarla; es una decisión de producto, no de este bloque. La clave actual no puede llegar por el camino del código: el pedido se arma solo con los valores nuevos (`wifi.py::procesar`).
- En la app del técnico, el filtro de documentos de `despacho.py` (`\b\d{4,12}\b`) puede mostrar como «(documento)» una clave con un tramo de 4 a 12 dígitos. La bandeja la muestra entera.
- El pedido se antepone solo si es de un renglón y de hasta 150 caracteres: la validación de un comprobante de pago arma uno de varios renglones que ya va entero al resumen.

**VERIFICADO (01/12/2026):**
  - `tests/test_resumen_a_pedido.py`: 44/44, con el bloque 1b (valor copiado bien queda; con una letra cambiada, o con comillas “” y «», se reemplaza; el tope no deja media clave; el pedido al escalar va primero, no se repite, y uno de varios renglones no entra). Seis mutaciones, hechas sobre una COPIA del repo: las seis mueren;
  - `test_relevo_escalada`, `test_escalada_forzada`, `test_nucleo_sin_tenants`, `test_timeouts_modelo`, `test_registro_sin_pii`: en verde;
  - frontend: 60/60 en la franja y el proxy. La mutación F1 —la que se desplegó— aplicada sobre una copia de `src`: la detectan tres pruebas;
  - `vite build` de producción: compila.

**NO VERIFICADO:** que el modelo copie bien el valor en conversaciones reales (la comprobación en código solo garantiza que lo que queda está en el chat), y la franja en un navegador.

### 8.55 DECISIÓN — Lo adicional de TV se calcula solo, el técnico lo confirma o lo corrige con su motivo, y va con su etiqueta (01/12/2026)

**El origen.** El usuario: *«cómo se hace para que calcule automático los gastos adicionales como puntos de TV y metraje extra de cable coaxial»*. Hasta hoy la tarjeta de puntos de TV calculaba **material** (conectores, spliter, cable) y la plata la escribía el técnico a mano en un campo `dinero` de la plantilla. Decidió tres cosas: *«el sistema le muestra al técnico y él confirma si es correcto, y en caso de que no sea correcto se pide el correcto con su explicación»*; *«los adicionales se suman pero llevan su etiqueta diferente: valor instalación y adicional»*; y *«tiene que quedar configurable desde la plataforma»*.

**Qué se decidió.**

1. **La tarifa es de la empresa, por tipo de trabajo**, en el mismo editor de «Puntos de TV» de Plantillas (CLAUDE.md §3.3): etiqueta (de fábrica «Adicional»), puntos incluidos, precio por punto adicional, metros de cable incluidos y precio por metro adicional (`PuntosDeTv`, migración 0070). Con los dos precios en 0 no se cobra nada, y así nace todo tipo de trabajo existente. «20.000» se entiende como veinte mil.
2. **La cuenta**: `max(0, puntos − incluidos) × precio por punto + max(0, metros de cable de la empresa − incluidos) × precio por metro`. La hace la app sin señal (`cobroDeTv`), y es la misma de `puntos_de_tv.calcular`: los dos lados se prueban con los mismos casos. El precio por metro exige el cable elegido, porque sin él la app no pregunta metros.
3. **El técnico ve el desglose y confirma.** Si dice «No es correcto», escribe el valor que cobró y por qué. **El servidor exige esa regla**: un valor distinto del calculado sin una explicación de al menos 5 letras se rechaza (`validar_cobro`). En $0 no se pregunta nada.
4. **Viaja en los datos de la orden con claves `_tv_*`**: puntos, metros, calculado, cobrado y explicación. No pueden chocar con un dato de la plantilla, porque esos ids empiezan siempre con una letra. Se guardan **juntas**, en una sola transacción local (`guardarCampos`), porque el servidor las exige en un solo envío.
5. **En Dinero salen como un concepto aparte, con su etiqueta**, sumado al «Valor de la instalación». Si el técnico cambió lo calculado, debajo dice cuánto era y su motivo. Aparece también en una orden cuya plantilla no tiene ningún campo de dinero. La revisión del cierre lo suma con su etiqueta.
6. **A WispHub sigue yendo solo el valor de la instalación.** Viaja al crear la instalación, al confirmar el contrato y antes de que se instalen los puntos, y el proveedor ignora el costo si se escribe después (medido con la OT-22, `test_contrato_del_proveedor::test_a6`). Mandarle la suma exigiría verificar en vivo otro camino de su API. Queda abierto como pregunta al usuario.

**Revisor de PII, 01/12/2026: sin bloqueantes. Se corrigieron un IMPORTANTE y un MENOR.**
- **IMPORTANTE:** la explicación llegaba al modelo por el cotejo del reporte contra el ticket (`cotejo_del_reporte.cotejar` manda todo `orden.datos`, y `nucleo/canales/cotejo.py` no la redacta). Ahora las `_tv_*` no entran al cotejo: no responden a «¿lo que hizo atiende al ticket?» y el material de TV ya va como consumo.
- **MENOR:** la revisión del cierre copiaba la explicación a su texto, que se guarda en la foto de Cerradas, en un evento y en la terminal de `por_que_no_cerro`. Ahora dice «el técnico cambió lo calculado: el motivo está en Dinero».
- **Queda abierto (previo a este bloque):** el cotejo manda sin redactar **todo** el texto libre de la plantilla («Qué encontró», etc.). Aplicar `redactar()` en `nucleo/canales/cotejo.py` lo cerraría para todos; toca `nucleo/` y es otro bloque.

**VERIFICADO (01/12/2026):**
  - backend contra PostgreSQL real: `test_cobro_de_tv` 33/33 (la tarifa y sus rechazos, la cuenta, la regla de la explicación por función y por HTTP, Dinero con dos etiquetas y la nota, la revisión del cierre, el cotejo sin `_tv_*`). Junto con `test_puntos_de_tv`, `test_dinero_de_los_tecnicos`, `test_revision_del_cierre` y las tres del cotejo: 136 en verde. `makemigrations --check`: sin cambios pendientes;
  - siete mutaciones sobre COPIAS montadas encima del archivo, sin tocar el worktree, y las siete mueren: la regla de la explicación apagada (5 rojos), Dinero sin lo adicional (3), la vista sin separar el cobro (1), la tarifa sin punto de miles (3), el cotejo con las `_tv_*` (1); y en la app, saltar la confirmación y saltar la explicación;
  - app: `puntos_de_tv_test.dart` 25/25 (la cuenta con los mismos casos que el servidor, confirmar, corregir con motivo, cambiar los puntos borra lo confirmado, $0 no pregunta, sin tarifa no pregunta);
  - web: 33/33 (el ejemplo del editor da $62.500 igual que la app y el servidor, el formulario manda la tarifa, Dinero).

**NO VERIFICADO:** la pantalla en un teléfono real y en un navegador, y la sincronización de las `_tv_*` contra el servidor real desde la app (la cola es la misma de todos los datos de la orden, probada con la fuente falsa).

**Y LOS METROS, POR TRAMOS (01/12/2026, el mismo día, ya desplegado lo anterior).** Al ver la pantalla, el usuario preguntó por *«reglas de que después de tantos metros de cable coaxial se cobra tanto por metro adicional»*. Eso ya era la regla simple. Le ofrecí tramos y contestó: *«sí, agrégalo por tramos»*.
- La tarifa de metros pasa a ser una lista `tramos_de_metros = [{desde, precio}]`, de hasta 5. Cada tramo rige **desde** su metro **hasta** donde empieza el siguiente, y antes del primero es lo incluido. Con «desde 30 a $1.500» y «desde 50 a $2.000», 60 m son 20 × 1.500 + 10 × 2.000 = **$50.000**. Un solo tramo es la regla simple.
- La migración 0071 copia la regla simple de la 0070 como un tramo, para la que ya tuviera precio. Las dos columnas viejas se conservan y se escriben con el primer tramo, pero no se leen: borrarlas haría caer el código viejo durante el despliegue.
- La app muestra una fila por tramo con metros cobrados («20 m de cable (desde 30 m)»). El editor tiene «+ Agregar tramo» y el ejemplo recorre todos los tramos.
- **VERIFICADO:** las mismas cinco cuentas por tramos (60, 45, 50 y 30 m, y 3 puntos con 60 m) dan igual en el servidor (`test_b2`), la app y el editor web. Hay pruebas de tramos desordenados, repetidos, más de 5, sin cable, y de la migración. En total: servidor 104, app 31 y web 35 en verde, `makemigrations --check` limpio y `vite build` compila. Hice que cada tramo cobrara todos los metros sin su tope, sobre una copia, en el servidor y en la app: las pruebas lo detectan en los dos.

### 8.56 DECISIÓN — El dinero de los técnicos se ve por día, y los días anteriores quedan en un registro (02/12/2026)

**El origen.** Con el cobro de TV ya desplegado, el usuario: *«en la parte de dinero del técnico debe ser separado por día y debe quedar guardado el registro de días anteriores»*. La pantalla Dinero mostraba lo pendiente de cada técnico todo junto, y de lo ya recibido solo las últimas 20 entregas. Lo cobrado y lo entregado nunca se borraban, pero un día ya entregado dejaba de verse.

**Qué se decidió.**

1. **El día de un cobro es el día en que el técnico estuvo en la casa, en la zona de la EMPRESA** (`common.org_time.resolve_timezone_name`, la misma que decide el «hoy» del resto del sistema). Sale de cuándo terminó en campo y, si no consta, de cuándo se cerró, se empezó, estaba programada o se creó. **Nunca de `updated_at`**: cualquier edición posterior movería el cobro de día.
2. **Lo que se debe va separado por día, el más viejo primero**, con la suma de cada día y un botón «Recibir este día» cuando hay más de uno. «Recibí todo» sigue. Recibir un día usa la misma ruta y la misma regla: se recibe la cifra que se ve, y si cambió no se recibe nada.
3. **El registro por día** (`GET /api/campo/dinero/historial/`, solo gestión) muestra cada día y cada técnico, con lo cobrado, lo entregado y lo que falta, **también los días ya entregados enteros**. Sin fechas son los últimos 30 días; se elige un rango de hasta 92. Sin ese tope, «desde 2020» recorrería todas las órdenes con dinero en cada carga.
4. **No se guarda nada nuevo, y es a propósito.** Lo cobrado ya vive en cada orden, y cada entrega es una fila que no se edita ni se borra (`EntregaDeDinero`). Un resumen guardado aparte podría quedar distinto de esas dos cosas; calculado, no puede. Si el técnico corrige una cifra después, el día lo muestra: cobrado nuevo contra entregado viejo.

**VERIFICADO (02/12/2026):**
- backend contra PostgreSQL real: `test_dinero_por_dia` (el día de la empresa contra UTC con la misma orden; de dónde sale el día y que una edición no lo mueve; separado por día con su suma; recibir un día deja los otros; un día entregado sigue en el registro; el rango, sus topes y por HTTP solo gestión). Junto con `test_dinero_de_los_tecnicos` y `test_cobro_de_tv`: 78 en verde;
- web: la carga pide el registro con el rango de la dirección, y si el registro falla lo dice sin tapar lo que se debe; el nombre del día no se corre por la zona del navegador.

**NO VERIFICADO:** la pantalla en un navegador.

### 8.57 DECISIÓN — El censo de una caja llena: el código dice qué puerto es de un cliente cancelado (02/12/2026)

**El origen.** El usuario: *«en el proceso de instalación, en algunos casos se realiza un censo en caso de que la caja a la que se conectará el cliente esté llena; toca validar los precintos de esa caja y confirmar que entre esos precintos haya un usuario cancelado, y ocupar ese puerto para la instalación»*. En WispHub, «Usuario Antena» (`usuario_cpe`) es el precinto y «Password Antena» (`password_cpe`) es la caja. Aprobó las cuatro recomendaciones: solo «Cancelado» libera y es configurable; Dexter no escribe en la ficha del cancelado; un precinto sin cliente no libera; sin señal se anota y se consulta al volver.

**Medido antes de construir (02/12/2026, solo lecturas sobre los 7.750 clientes, `verificador-de-api`; detalle en la skill de WispHub).**
- `usuario_cpe` **filtra de verdad y compara exacto**: un valor imposible da 0, «94» no trae «9429». No hay ningún filtro por caja.
- El listado **no devuelve** `usuario_cpe`, pero sí `estado` y `password_cpe`.
- El 21 % de los clientes no tiene precinto, y entre los cancelados el **54 %**: muchos cancelados no van a aparecer, y esos puertos los decide la oficina.
- El **44 %** no tiene la caja cargada.
- **194 precintos** están repetidos, 59 de ellos entre clientes que no están cancelados.
- 249 precintos empiezan con cero: «0123» y «123» son distintos.

**Qué se decidió.**
1. **La regla vive en el código del motor** (`nucleo/seguimiento/censo_de_caja.py`), no en el modelo. Por cada precinto:
   - sin cliente → revisar;
   - todos sus clientes en un estado que libera → libre, salvo que alguno tenga **otra caja cargada** → revisar;
   - ninguno → ocupado;
   - unos sí y otros no → revisar;
   - una respuesta que no es la de un precinto (más filas o un `count` distinto) → no se pudo.

   **Una caja vacía no contradice**, por el 44 % medido: el precinto físico en esa caja ya es la prueba. «CAJA NO MARCADA» cuenta como vacía.
2. **Configurable por empresa, sin valor por defecto**: `censo_de_caja.estados_que_liberan` y `cajas_sin_dato`. Si la lista está vacía, ningún puerto se libera. Se editan en Supervisor NOC → Censos de caja, a través de Django, que deduce la empresa del usuario (sin sumar una aparición más a la deuda D5). La herramienta `buscar_cliente_por_precinto` se encuentra por su marca, es de solo lectura y el esquema le prohíbe ser invocable por un servicio o estar en el catálogo del modelo, como la de IP.
3. **El teléfono ve el veredicto y un motivo de texto fijo**; nunca el cliente. De la ficha, el motor saca solo el id y el estado, y la caja ni eso: solo si coincidió, porque en otro proveedor ese campo puede ser una contraseña.
4. **El técnico usa UN puerto libre por orden**. Esa línea queda «por limpiar» y se avisa a gestión. **La ficha del cancelado la limpia una persona a mano**: escribir en la ficha de otro cliente la reemplaza entera en WispHub. Lo por limpiar se busca en todos los censos, no solo en los últimos.
5. **La empresa decide en qué paso aparece**: es un botón de paso más de la plantilla (`censo`), como `onu` e `ip`.

**Límites que quedan.**
- Sin señal no hay veredicto. Lo anotado sigue en pantalla mientras esté abierta: **si se cierra la app sin señal, se pierde** (no se guarda en la cola local).
- No se comprueba en SmartOLT si la ONU del cancelado sigue en línea. Es una mejora propuesta y no está construida.
- No se guarda foto de la caja.

**Auditorías del 02/12/2026, antes de integrar.**
- **`auditor-de-frontera`: sin bloqueantes. Se corrigieron sus cuatro hallazgos IMPORTANTES:**
  - **Un estado que se normaliza a vacío** («-», «?», un texto sin letras latinas) **liberaba toda fila sin estado** (medido con una sonda). Ahora el esquema los rechaza, y la regla nunca libera un estado vacío aunque se cuele.
  - **Dos técnicos de la misma orden podían ocupar dos puertos a la vez.** Ahora la orden se bloquea antes de comprobar.
  - **Se aceptaba el «libre» de un censo viejo.** Ahora solo vale el último censo listo de la orden, y de menos de 4 horas.
  - **La configuración la escribían supervisor y operaciones, y sin autor.** Ahora la escribe **solo ADMIN**, como el otro lugar de Django que escribe la config (`solicitudes/gestion.py`), y la versión lleva quién la cambió.
- **También se cerró:**
  - con una configuración degradada (el motor sin base cae al YAML de la imagen), el censo no corre: el YAML trae `[Cancelado]` y lo reencendería;
  - un campo de caja que **falta** en la fila ya no cuenta como caja vacía: da `no_se_pudo`;
  - la herramienta tiene que ser GET;
  - hay pruebas de una línea real de otra orden y de un rol del modelo que la pida.
- **`revisor-de-pii`: sin bloqueantes ni importantes.**
  - Del cliente solo salen el id y el estado, y solo hacia la oficina; al teléfono, el veredicto y un texto fijo.
  - Los logs nuevos registran el tipo, sin valores.
  - **MENOR, documentado y no cerrado:** comparar la caja deja salir un dato (si coincidió). En otro proveedor ese campo puede ser una contraseña: ahí `campo_caja` va vacío (comentario en el esquema).
  - **MENOR, anotados:** un técnico de una orden puede preguntar por cualquier precinto (queda el rastro); y el anonimizador de copias locales no toca `campo_linea_de_censo`.

**VERIFICADO (02/12/2026):**
- **motor:** `tests/test_censo_de_caja.py` en verde, sin red. Cubre:
  - los cinco veredictos;
  - la caja normalizada pero completa;
  - el cero adelante;
  - el filtro ignorado y el proveedor caído;
  - que no salen cédula, nombre, contraseña ni caja;
  - que falla cerrado sin estados ni herramienta;
  - el esquema contra invocable, escritura, POST y un rol del modelo;
  - un estado vacío que no libera y la caja ausente.

  Junto con `test_nucleo_sin_tenants`, `test_editor_config` y `test_registro_sin_pii`, en verde.
- **backend contra PostgreSQL real:** `campo/tests/test_censo_de_caja.py` 23/23, junto con puntos de TV y las ocho suites de plantillas: 182 en verde. `makemigrations --check` sin cambios pendientes.
- **mutaciones sobre copias, las ocho mueren:**
  - mezcla activo + cancelado que sale libre;
  - sin comparar la caja;
  - un veredicto desconocido aceptado;
  - usar un puerto que no es libre;
  - aceptar un censo que no es el último;
  - quitar «solo ADMIN»;
  - más las dos del motor ya contadas.
- **web:** `censos/page-server.test.js` y el menú, 20/20.
- **app:** `censo_de_caja_test.dart` 5/5. Cubre: anotar, consultar y mostrar; usar un puerto y no ofrecer otro; sin señal no se borra lo anotado; sin caja o sin precinto no consulta; apagado contra «no se pudo saber».

**NO VERIFICADO:**
- la cadena completa contra WispHub de verdad: el filtro está medido, pero un censo de punta a punta no se corrió;
- la pantalla en un teléfono y en un navegador;

**EN PRODUCCIÓN (02/12/2026):** deploy `6d5b20a7` a las 13:35 de Bogotá, verificado en los archivos publicados. La configuración se cargó después con `cli/activar_censo_de_caja.py rapilink --aplicar`, que la deja en la **versión 361**: agrega solo la herramienta y la sección, por `editor._editar`, y antes hace un simulacro. `diferencias_config.py` ya no muestra ninguna de las dos. El primer intento lo frenó la guarda de alineación: otra sesión había subido 3 commits después del deploy. Se trajeron (eran de inventario y de la fuente de íconos, sin tocar el motor ni la configuración) y recién ahí se aplicó. La app que trae el censo es la **1.0.37**.

**Y un error que se desplegó y se corrige acá (02/12/2026).** Al marcar «Censo de caja llena» en la plantilla, guardar dio «El paso 'paso_1' tiene botones que la aplicacion no conoce». La causa: `campo/services/validador.py` tenía **su propia copia** de la lista de botones, escrita a mano. Se agregó `censo` a `plantillas.BOTONES_DE_PASO` y no a esa copia. Las pruebas del censo nunca guardaban una plantilla con el botón, así que no lo vieron. Ahora el validador importa la lista, y `test_plantillas_editables::test_z3b` pasa cada botón que ofrece el editor por las dos puertas. Con el validador viejo, esa prueba falla justo en `censo`.

### 8.58 DECISIÓN — Un botón de un paso puede salir «solo si» el técnico eligió una respuesta (02/12/2026)

**El error que lo originó.** El usuario probó el censo de caja llena (§8.57) en una instalación y no le apareció: el botón estaba marcado en otro paso. Y aclaró cómo lo quería: «debería salir apenas se presiona no en hay puerto disponible en la caja». Hasta acá un botón salía SIEMPRE en su paso, sin depender de ninguna respuesta.

**Qué se decidió.**
- En el editor de Plantillas, cada botón marcado en un paso tiene un «Mostrar solo si…»: se elige una pregunta de opciones y una de sus respuestas (por ejemplo «¿Hay puerto disponible en la caja?» = «No»). Sin elegir nada, sale siempre, como antes.
- Es configuración de cada empresa en SU plantilla (CLAUDE.md §3.3): sirve para cualquier botón (`contrato`, `reportar`, `ip`, `onu`, `censo`), no solo para el censo.
- **Es solo presentación.** Esconde la tarjeta en la app; el servidor no la usa para autorizar nada. El censo valida lo suyo por su cuenta (§8.57).

**Cómo vive.**
- Definición del editor: `condiciones_de_botones: {"<paso>": {"<botón>": {"campo": "<título del dato>", "valor": "<opción>"}}}`. Por título, que es lo que ve quien edita.
- Esquema publicado: `pasos[i].botones_si = {"<botón>": {"campo": "<id del dato>", "valor": "<opción exacta>"}}`. Por id, que es como la app guarda las respuestas y lo que sobrevive a un cambio de nombre. `leer_definicion` lo devuelve por título, así abrir y guardar no lo borra.
- Se RECHAZA, en `componer` y otra vez en `validador.py` (las dos puertas dicen lo mismo): un botón que no está marcado en ese paso, un dato que no existe, un dato que no es de opciones, una respuesta que el dato no ofrece y dos datos con el mismo nombre. Cualquiera de esas escondería el botón para siempre, y quien edita creería que aparece «cuando dicen No».
- En la app, una condición que no se entiende esconde el botón; nunca lo deja a la vista siempre.

**VERIFICADO (02/12/2026):**
- **backend contra PostgreSQL real:** las suites de plantillas, validador y esquema, 229 en verde (`test_plantillas_editables` z5 a z7 son las nuevas).
- **web:** `plantillas/condiciones.test.js` y las otras dos suites del editor, 27/27.
- **app:** `instalacion_en_la_ejecucion_test.dart` y `censo_de_caja_test.dart`, 20/20: el botón aparece al tocar «No» y se va al tocar «Sí».
- **mutaciones sobre copias:** mueren tres de cuatro (la app que ignora la condición; `componer` y el validador que aceptan una respuesta inexistente). **Sobrevive una:** quitar el `setState` nuevo de `_onFieldChanged`. Ese `setState` solo adelanta el redibujo a antes de escribir en SQLite, porque `_triggerSavedBanner` ya redibuja la pantalla. La prueba no distingue ese orden.

**NO VERIFICADO:** la pantalla en un teléfono y el editor en un navegador. La app que lo trae es la **1.0.38**.

### 8.59 DECISIÓN — Una plantilla armada a mano se puede editar si guardarla no le cambia nada (03/12/2026)

**El error que lo originó.** El usuario quiso ponerle el «Mostrar solo si…» (§8.58) a su plantilla de instalación. No pudo: era la única que Despacho elige para «Instalacion Nueva» y figuraba como **«Armada a mano: no se edita acá»**. El único motivo era «el reporte de bloqueo pide datos propios». Esos datos los había puesto `motivos_del_bloqueo`: «Por qué no se puede seguir», en botones.

Probó primero en otra plantilla que sí se edita. Esa no tiene asuntos, así que no la usa ninguna orden automática. Ahí aparece el costo real de trabar: quien edita termina editando la plantilla equivocada.

**Qué se decidió.**
- **Los datos propios de un reporte ya no traban el editor.**
  - El editor no los edita: los muestra («Pide: …. Se conserva al guardar») y los conserva.
  - Los copia el **servidor**, de la versión vigente a la nueva (`_conservar_datos_de_reportes`, dentro de `publicar`). Si el navegador los manda, se ignoran. Así ningún camino nuevo puede escribir el formulario de un reporte: hasta hoy solo lo cambiaba un comando.
- **El control que no depende de haber previsto el caso.** `leer_definicion` ahora rearma la plantilla con el editor y la compara con la publicada. Si abrirla y guardarla sin tocar nada cambiaría algo, la plantilla no se ofrece para editar, y el motivo dice dónde está la diferencia. Ejemplos: «pasos › «Puerto y acceso» › descripcion (se perdería)», o un paso sin datos que desaparecería. Antes, lo que nadie había anotado como motivo se perdía al publicar sin ningún aviso: era D7 (CLAUDE.md §13) en las plantillas.
- **Se compara como lo leen la app y el validador**, sin lo que da igual:
  - el id de un paso;
  - `obligatorio` repetido en `reglas.required`;
  - `opciones` repetidas en `reglas.options` (las deja `permitir_otro`);
  - una foto sin `tipo`;
  - las fotos de un reporte sin declarar.

  Por eso abrir y guardar una plantilla armada a mano tampoco saca una versión nueva si no se tocó nada.

**VERIFICADO (03/12/2026), backend contra PostgreSQL real:**
- `test_plantillas_editables` r1 a r6:
  - el bloqueo de `motivos_del_bloqueo` se conserva tal cual al poner el censo «solo si»;
  - guardar sin tocar no crea versión;
  - el navegador no puede inyectar datos de un reporte;
  - tres pérdidas que nadie previó traban y se nombran;
  - las 7 plantillas del catálogo pasan su propio control, también con el bloqueo encima.
- `test_fotos_en_los_reportes::test_d2` se cambió: afirmaba la regla vieja.

**NO VERIFICADO:** que la plantilla real de Rapilink pase el control. Su esquema vive solo en producción. Si no lo pasa, «Ver» muestra la diferencia exacta, en vez del motivo de antes.

### 8.60 DECISIÓN — Una caja sin marca se censa con una casilla, y el «otra caja» sigue yendo a la oficina (03/12/2026)

**El error que lo originó.** El usuario probó el censo en una caja sin marca. Tuvo que escribir «sin marca» en un campo obligatorio, y un precinto de cliente cancelado salió «registrado en otra caja: lo revisa la oficina». Lo leyó como una falla: «si pongo sin marca puede buscar por caja sin marca y fallar».

**Qué se decidió.** La decisión la tomó el usuario (03/12/2026), entre dos opciones:
- **Elegida:** con la caja sin marca, si la ficha del cancelado dice otra caja, **lo revisa la oficina**.
- **Descartada:** que saliera libre. Sin marca, nada confirma que ese puerto sea de esta caja. Y un precinto mal leído (7004 por 7064) liberaría el puerto de un cliente activo.

Si la ficha no tiene caja, o dice que no la sabe (`cajas_sin_dato`), el precinto sale libre como siempre.

**Cómo vive.**
- **El motor no cambia:** ya hacía exactamente eso.
- **La app (1.0.39)** suma la casilla «La caja no tiene marca». Con la casilla marcada, el campo Caja se apaga y viaja «Sin marca» (`cajaSinMarca`).
- **El servidor** reconoce ese texto (`CAJA_SIN_MARCA`, también escrito a mano, como en la 1.0.38). Al técnico le explica por qué el precinto va a la oficina: «La caja no tiene marca y ese cliente cancelado figura en una caja: lo revisa la oficina».

**VERIFICADO (03/12/2026):**
- `test_censo_de_caja` F1–F2 contra PostgreSQL real: 26/26, y mueren las 2 mutaciones del motivo.
- `censo_de_caja_test.dart`: la casilla apaga la caja, y lo escrito antes de marcarla no viaja.

**NO VERIFICADO:** la casilla en el teléfono.

### 8.61 DECISIÓN — «Usar este puerto» contesta que ya hay puerto (03/12/2026)

**El pedido.** El usuario: «al momento de presionar usar puerto debería cambiar automático el hay puerto no a sí».

**Qué se decidió.**
- El censo sale por la condición de su botón (§8.58), por ejemplo «¿Hay puerto disponible?» = «No». Cuando el servidor **confirma** «Usar este puerto», la app contesta esa misma pregunta con la **otra** opción. Si falla, no toca nada.
- Funciona solo si la pregunta tiene **exactamente dos** opciones. Con tres o más no hay una «otra» que se pueda elegir sin adivinar, y no se toca nada. No hace falta configuración: la pregunta es la que la empresa eligió como condición del botón.
- La respuesta se guarda como cualquier otra (SQLite primero, después la cola). Con «Sí», la tarjeta del censo deja de mostrarse en el paso. El censo y el puerto usado siguen registrados del lado del servidor.

**VERIFICADO (03/12/2026), app 1.0.40:**
- `respuestaAlConseguirPuerto`, 5 casos.
- En la pantalla de la orden: tocar «No», abrir el censo y usar el puerto guarda `puerto = Sí`, y la tarjeta se va.
- Si «Usar» falla, el formulario no se entera.
- Mueren las 2 mutaciones: el cableado en la pantalla y la guarda del error.
- La prueba de la pantalla encontró un fallo que la unitaria no veía: `firstWhere(orElse: () => null)` revienta con una lista tipada.

**NO VERIFICADO:** en el teléfono.

### 8.62 DECISIÓN — El censo suma el PON de la caja y la dirección como evidencia, sin cambiar ningún veredicto (03/12/2026)

**El pedido.** El usuario: «que la IA compare si las direcciones tienen alguna similitud, y […] que consulte los clientes activos y suspendidos, los busque en SmartOLT encontrando similitud en el tablero y puerto, que también sirve para validar en caso de no encontrar precinto y se quieran registrar». Para un precinto que no aparece: «que la oficina lo registre en la ficha del cliente».

**Qué se decidió.** Diseño y plan en `SPEC/objetivos/censo-con-smartolt.md` y `.plan.md`, aprobados por el usuario. Enfoque A: evidencia dentro de la misma consulta y sin lista de candidatos.

Decisiones del usuario:
- Las direcciones se comparan **entre los clientes de la caja**.
- SmartOLT se consulta **solo para activos y suspendidos**, porque un cancelado ya no tiene ONU.
- **Ningún veredicto cambia.**

**Cómo vive.**
- **PON de la caja.** El motor (`nucleo/seguimiento/censo_de_caja.py`) lee en SmartOLT la ONU de cada activo o suspendido. Usa una herramienta propia, `leer_pon_de_onu`, que se encuentra por marca, no es de ningún agente y tiene el reintento hexadecimal.
  - El PON de la caja es el de la **mayoría estricta**, con al menos 2 clientes.
  - Cada precinto queda `coincide`, `otro_pon` o `sin_dato`.
  - Un dato que falta nunca se lee como sospechoso.
  - Como mucho **24 consultas** por censo.
- **Dirección.** La compara el código (`nucleo/seguimiento/direcciones.py`): normalización de abreviaturas y Jaccard.
  - Entran todos los clientes, cancelados incluidos.
  - El **aviso sale apagado**, porque `umbral_de_direccion` no tiene valor por defecto. La similitud se guarda igual, y `medir_direcciones_del_censo` muestra su reparto para elegir el umbral.
- **Lo que ven.**
  - El técnico ve el PON de la caja y un aviso por precinto.
  - La oficina ve además, en un precinto sin cliente, «Búscalo en OLT… · tarjeta… · puerto…».
  - La configuración (estados con ONU y umbral) se edita en la pantalla de censos.
- **Privacidad.** Ninguna dirección, nombre ni serial sale del motor: ni en la respuesta, ni en el log, ni en la base.

**VERIFICADO (03/12/2026):**
- Pruebas:
  - motor: `test_censo_de_caja` (secciones 10 a 12) y `test_direcciones`;
  - backend contra PostgreSQL real: 120 en verde;
  - app 1.0.41 y vitest de censos, 8/8.
- Mutaciones sobre copias, mueren las 4:
  - que la señal cambie un veredicto;
  - quitar el tope;
  - leer «sin dato» como «otro PON»;
  - marcar con el umbral apagado.
- `revisor-de-pii`: sin fugas. Sus dos defensas se agregaron:
  - la herramienta no se ofrece en `/agentes`;
  - una guarda del log que muere si se loguea el serial.
- `verificador-de-api`, en vivo con la ONU de prueba: `olt_id`, `olt_name`, `board` y `port` existen y llegan como texto. La tarjeta puede ser «0»: se corrigió el caso en que llega como número. `odb_name` existe pero puede venir vacío.

**Lo que cambió la auditoría independiente.** Todas las pruebas falseaban el ejecutor entero, así que no veían ni el tiempo, ni el reintento, ni los precintos con varias filas. Arreglos, cada uno con una prueba que se probó revirtiendo el arreglo en una copia:
- **SmartOLT colgado** podía hacer salir el censo entero como «no se pudo»: 24 consultas de 15 s contra 150 s de espera. Ahora hay un **presupuesto de 40 s**, 5 s por petición y corte después de 3 fallos seguidos.
- **El tope cuenta peticiones, no llamadas.** Con el reintento hexadecimal, una llamada son dos.
- **La mayoría cuenta precintos, no ONUs.** Un precinto mal leído con 4 clientes de otra caja imponía su PON y marcaba a los buenos.
- **Las filas de un mismo precinto no comparan su dirección entre sí.** Un cliente recontratado en la misma casa se parecía a sí mismo, con 1,0, y ensuciaba la medición del umbral.
- **«Búscalo en…» se arma desde el dato.** Antes se armaba cortando texto, y perdía tarjeta y puerto si el nombre de la OLT tenía paréntesis.

**NO VERIFICADO:**
- Que la fila de WispHub `?usuario_cpe=` traiga `sn_onu` y `direccion`. No hubo clave de WispHub en el entorno de prueba: 403. `sn_onu` tiene antecedente medido en el listado; `direccion` no. Si no vinieran, las dos señales salen `sin_dato` y los veredictos no cambian.
- La pantalla en el teléfono y en el navegador.
- Que la config de producción tenga la herramienta y los campos nuevos: **no se aplica sola** (CLAUDE.md §8).

**Después, en producción (03/12/2026, por la tarde).** Lo que quedaba pendiente arriba ya se midió:
- **La config está cargada.** Entró con `cli/activar_pon_del_censo.py --aplicar` (v388). `diferencias_config` ya no la marca. El humo dio 9/10 dos veces; el que cae es el fallo ya conocido del 19/10, el del prospecto al que se le verifica identidad, que no toca este catálogo.
- **WispHub trae `sn_onu` y `direccion`, comprobado por el efecto.**
  - Un censo real de 8 precintos en una caja sin marca dio el PON de la caja: «OLT-RAPILINKSAS_X7 · tarjeta 1 · puerto 11 (CTO 46)». El precinto puesto a propósito de otro puerto salió `otro_pon`, y el cancelado fue a la oficina.
  - `medir_direcciones_del_censo` contó 8 líneas con dirección, y ninguna de ellas usada. Hay **muy pocas para elegir un umbral**: sigue apagado.
- **Un hueco que solo se vio en la pantalla real.** La lectura de la configuración (`$lib/server/v2/censos.js`) copiaba solo 4 campos. Con todo cargado, la pantalla mostraba vacío «Estados con ONU», y **«Guardar» mandaba ese vacío y apagaba el PON**. Las pruebas probaban el guardado y no la lectura. Se arregló en `39c98034` con una prueba de lectura.
- **Pedidos del usuario frente a esa pantalla:**
  - **En cuál puerto figura.** «Otro puerto» no decía cuál. El motor manda `pon_donde_figura`: el primer PON del precinto que no es el de la caja, que es topología, igual que el de la caja. La base lo guarda (`LineaDeCenso.pon_donde_figura`), y la oficina lee «Figura en OLT… · tarjeta… · puerto… (caja)». El técnico no lo ve: su aviso ya le dice que revise la lectura.
  - **Los censos de una orden van juntos.** Seis «Consultar» de la OT-575 eran seis filas iguales. Ahora va arriba el último y, adentro, los anteriores. Se guardan enteros, porque una ficha por limpiar puede venir de uno de ellos. Cada censo sigue siendo un registro aparte, y es a propósito: «Usar este puerto» apunta a la línea de UN censo.
  - **La columna «Cliente».** El usuario pidió «otra columna que aparezca el nombre del cliente». **Esto cambió a propósito una regla escrita en una prueba**: el nombre no salía del motor. Ahora sale, pero solo en `nombres` y solo si la empresa declara `campo_nombre`. Va hacia la plataforma y de ahí a la pantalla de la oficina, que pide rol de gestión. Nunca al teléfono, al log ni al modelo.
    - El `revisor-de-pii` no encontró fugas. Marcó dos cosas, y las dos se arreglaron:
      - `anonimizar_campo` no borraba esos nombres de una copia local;
      - `campo_nombre` mal puesto mostraría una credencial. Ahora el esquema rechaza nombres de campo de clave, documento o token, y un valor que no es texto sale vacío.
    - **El token del motor está activo en producción** (medido el 03/12/2026, porque ahora `/interno/*` devuelve nombres):
      - **Por fuera:** `motor.dexteragente.com` publica solo `/canales/whatsapp`. Esa ruta contesta 403 sin `verify_token`, y `/interno/censo/configuracion` da el 404 de Traefik.
      - **Por dentro:** en el contenedor del motor, `MOTOR_SERVICE_TOKEN` está PUESTA, y un pedido sin `X-Servicio-Token` a `/interno/censo/configuracion` da **401**.
      - No se probó un recorrido de ruta (`..%2F`) contra el dominio público: el entorno de la sesión lo bloqueó. Aunque pasara, chocaría con el 401.

### 8.63 DECISIÓN — La foto coteja lo escrito: cédula, recibo y precinto, leídos en el teléfono (04/12/2026)

**El pedido.** El usuario: «cómo hacemos para que al momento de montar la foto corrija o rectifique que estén bien escritos los datos» … «y igual con el precinto» … «me refiero a cédula, recibo público y precinto». El serial de la ONU queda fuera: ya se lee con el lector de códigos, y el usuario dijo que para eso «está bien».

**Qué se decidió.** El diseño y el plan están en `SPEC/objetivos/cotejo-foto-datos.md` y `.plan.md`, aprobados por el usuario.

Decisiones del usuario:
- **Enfoque A:** el texto se lee **en el teléfono**, sin red y sin mandar la imagen a nadie.
- **Con el recibo se coteja la dirección.**
- **A nombre de otra persona**, la cédula fotografiada es la del titular nuevo.

**Cómo vive.**
- **La plantilla.** Cada foto puede llevar `cotejar` (`documento` | `direccion` | `precinto`). La valida `campo/plantillas.py`, como `solo_en_la_plataforma`, y no se reconoce por el título. Reglas:
  - `direccion` y `precinto` van una sola vez;
  - `precinto` exige un dato `precinto_del_cliente`.
  - Se edita en Plantillas con el selector «Comparar con».
- **La lectura.** `google_mlkit_text_recognition` 1.0.3, con el modelo latino **incluido** en la app (`com.google.mlkit:text-recognition`): lee sin señal.
  - El texto leído vive solo en memoria. No va a la base local, ni a la sincronización, ni a ningún log.
  - Una foto sin la marca no se lee.
- **La comparación.** Es código, no modelo (`lib/core/cotejo/cotejo_de_foto.dart`):
  - **Números:** se juntan los dígitos que la foto trae partidos («1.098.765.432»). La foto propone un número solo si hay **una** candidata a ≤2 dígitos en el documento, o a ≤1 en el precinto, donde el cero de adelante cuenta.
  - **Nombre:** se busca palabra por palabra, sin tildes ni eñes.
  - **Dirección:** se usan las abreviaturas de `nucleo/seguimiento/direcciones.py`, y al menos la mitad de las palabras tiene que estar en el recibo.
  - Ante la duda se responde «no se pudo leer», nunca un aviso dudoso.
- **Lo que ve el técnico.** Debajo del documento, del nombre y de la dirección en el contrato, y debajo del precinto en el formulario:
  - «La cédula dice …», con [Usar el de la foto] y [Dejar el mío];
  - «Coincide con …»;
  - o, en gris, «No se pudo leer la foto: revísalo a mano».
  - Si el documento lo corrigió la foto, en lugar de empujar a «A nombre de otra persona» dice «Corregido con la foto de la cédula».
  - **Nunca corrige solo y nunca frena la confirmación ni el cierre.**
- **No se coteja:** NIT, pasaporte, un número con letras, ni una foto que no esté en este teléfono.

**VERIFICADO (04/12/2026):**
- Backend: la marca se escribe, se lee y sobrevive a guardar sin tocar. 118 pruebas de plantillas en verde.
- El esquema viaja entero al teléfono (`serializers.get_schema`).
- Editor: compila sin avisos; vitest de plantillas 27/27.
- App: 12 pruebas de comparación, 5 de lectura (con un lector falso), 9 del contrato y 5 del precinto, todas vistas fallar primero.
- Suite completa de la app: 3 rojos e2e intermitentes, que no causó este cambio:
  - `e2e_003` pasa solo;
  - `e2e_002` falla 1 de 3 veces **igual** sin este cambio (medido 3+3 sobre la base).
- Un aviso vacío rompía «A NOMBRE DE OTRA PERSONA», porque `DexterBloque` separa cada hijo. Se corrigió con elementos opcionales.
- La primera compilación de release falló en R8 (`Missing class …chinese/japanese/korean/devanagari`): el plugin los declara `compileOnly`. Se arregló con `android/app/proguard-rules.pro`.
- **APK 1.0.42: 109,9 MB, contra 78,8 MB de la 1.0.41 (+31 MB).** Es el modelo latino incluido, con su librería nativa por cada arquitectura.

**NO VERIFICADO:**
- La lectura **en un teléfono real**, con una cédula, un recibo y un precinto de verdad: cuántas fotos no se leen y cuántos avisos son falsos. Las constantes (≤2 dígitos, ≤1, la mitad de la dirección) se afinan con ese uso.
- Que la plantilla de producción tenga las marcas: no se ponen solas. Las marca una persona en Plantillas, y las órdenes abiertas toman la versión nueva con `repuntar_plantilla`.

**Lo que cambiaron las dos revisiones finales (04/12/2026).**
- La de la 1.0.42 encontró, todo medido:
  - que la foto proponía pedazos del número («1098765» de «1.098.765.432»);
  - que una I u O mal leída hacía proponer quitar un dígito bueno;
  - que la dirección coincidía con casi cualquier recibo.
  Se arregló en `995db135`:
  - un número con puntos de miles es uno solo;
  - una I o una O pegadas a dígitos son 1 y 0;
  - la dirección se busca en una línea del recibo, con la vía y su número seguidos, y el umbral sube a 0,75;
  - mientras se escribe, el estado es `incompleto` y no se avisa.
- La de la 1.0.43 encontró, también medido:
  - que la «o» de «No.0514» se leía como cero y proponía «00514»;
  - que `incompleto` callaba para siempre al número que termina con un dígito de menos;
  - y falsos avisos de dirección: «Calle 45 B» contra «CL 45B», «Diagonal» contra «DIAG».
  Se arregló en `4c36a399`:
  - solo una O o I **suelta** cuenta como dígito;
  - `incompleto` aplica si faltan 2 o más caracteres, así que el aviso sale un carácter antes de terminar;
  - letra y número pegados se separan;
  - se suman «diag» y «transv».

### 8.64 DECISIÓN — Las verificaciones de la plantilla se ven como el técnico las usa (04/12/2026)

**El pedido.** El usuario, con la orden de instalación en el teléfono:
- «lo de probar conexión quitarlo»;
- «el equipo configurado que sea un checklist que tenga 1. wan configurada 2. wifi configurado 3. acceso remoto activo 4. clave de acceso cambiada, y que al final de marcar el checklist se auto presione listo o hecho»;
- «un solo botón de informado, quitar el no aplica»;
- «en contrato quitar el no aplica y el hecho se marque automático al llenar el contrato»;
- y que «Falta» diga cuál dato falta, con la ayuda y los botones más claros.

**Qué se decidió.** El diseño y el plan están en `SPEC/objetivos/pasos-de-instalacion-mas-claros.md` y `.plan.md`, aprobados. Todo es configuración de la plantilla (CLAUDE.md §3.3).

**Cómo vive.**
- **Una verificación puede declarar:**
  - `sin_no_aplica`;
  - `texto_del_boton`: la pantalla muestra «Informado», pero el valor guardado sigue siendo «Hecho»;
  - `lista`: de 2 a 8 sub-ítems. Al marcarlos todos queda «Hecho», y una vez hecha queda fija;
  - `se_marca_con: contrato`: sin botones. La ejecución la pone en «Hecho» si la orden tiene contrato no anulado, al abrir la orden y al volver del contrato.
- **«Comprobar conexión»** es un bloque por paso (`conexion`). Si la plantilla reparte bloques por paso y no le asigna uno, no sale.
- **«Falta: …»** nombra cada dato y cada foto. Si son más de 3: «y N más».
- **La ayuda de cada dato** va debajo de su título.
- **Botones:** el no elegido lleva borde; el elegido va lleno y con ✓.

**Decisiones de la implementación.**
- **Una lista ya «Hecho» no se desmarca.** El validador del servidor rechaza un valor vacío en una verificación obligatoria, y una verificación nunca se pudo des-hacer.
- **Lo marcado a medias no se guarda.** Se pierde al salir de la pantalla o al cambiar de paso.

**VERIFICADO (04/12/2026):**
- Backend: 105 a 120 pruebas de plantillas en verde, con ida y vuelta de las cuatro claves.
- Editor: compila sin avisos; vitest de plantillas en verde.
- App: verificaciones, contrato que marca solo, conexión por paso, «Falta» por nombre y salir olvida el texto leído, todo visto fallar primero.
- El revisor midió además:
  - una orden sin `se_marca_con` hace 0 llamadas al contrato;
  - la conexión declarada en el último paso sale una sola vez.
- Suite completa de la app:
  - los rojos son los e2e intermitentes ya medidos;
  - el `e2e_jornada_completa 1` fallaba por una base de prueba vieja en `.dart_tool/sqflite_common_ffi/databases`: en un worktree limpio pasa con el mismo commit, y borrada esa base, también.

**NO VERIFICADO / PENDIENTE:**
- **Qué otras plantillas de producción reparten bloques por paso.** Esas pierden «Comprobar conexión» con la 1.0.43 si no se les asigna `conexion`. Se mira con una consulta de solo lectura antes de repartir la APK; la 1.0.42 ignora el bloque nuevo.
- **Pendientes menores:**
  - «Falta» lista primero datos de otros pasos;
  - `se_marca_con` sin `sin_no_aplica` deja «No aplica» aceptable en el servidor;
  - si no hay señal al volver del contrato, el dato sigue «Pendiente» hasta reabrir la orden.

### 8.65 DECISIÓN — Al guardar una plantilla, las órdenes que nadie empezó pasan solas a la versión nueva (04/12/2026)

**El pedido.** El usuario: «¿cómo se hace para que las actualizaciones que se hagan abarquen todas las órdenes actuales y nuevas?». Eligió la opción 1 de 2. La 2, mover también las empezadas cuando todo lo que ya respondieron siga siendo válido, queda como paso siguiente, con su propia revisión.

**Cómo vive.** «Guardar» en Plantillas publica la versión y llama `repuntar_plantilla.al_publicar(tipo)`. Usa la misma regla y el mismo bucle con bloqueo que el comando:
- solo `asignada`, sin `datos` y sin evidencias;
- se relee bajo `select_for_update` y se vuelve a preguntar;
- `update()` sin tocar `revision`.

La respuesta trae `ordenes_movidas` y `ordenes_en_otra_version`, y el aviso dice: «N órdenes abiertas que nadie había empezado pasaron a la nueva. M siguen con la anterior porque ya tenían algo escrito.» El comando sigue existiendo para simular y leer el diff.

**Por qué no las empezadas.** Lo escrito se validó contra su versión. Por ejemplo, un «No aplica» en una verificación que ahora no lo tiene sería inválido en la nueva.

**VERIFICADO:**
- Una orden sin empezar pasa y una con datos se queda (`test_c_` de `test_plantillas_editables`).
- El comando sigue igual (`test_repuntar_plantilla`): 118 en verde.
- El aviso, en vitest: 28/28. Las dos pruebas nuevas fallan con el código anterior.

**AMPLIADO EL MISMO DÍA: todas las que el técnico no terminó.** El usuario no aceptó que la empezada quedara atrás: «lo correcto sería que al actualizar algo en plantilla se aplique en todas las órdenes que la tengan cargada, sin hacer comando ni creando más órdenes nuevas». Aprobó la propuesta. La ficha es `SPEC/objetivos/plantilla-llega-a-todas-las-ordenes.md`.
- **Qué órdenes pasan:** las de estado asignada, en camino, en sitio, bloqueada o corrección requerida, empezadas o no.
- **Lo respondido** se valida con `validar_campos_tecnicos` contra la versión nueva. Lo que no pasa se quita y el aviso lo nombra: «En 1 orden se borró una respuesta que la nueva versión no acepta: #575 (Contrato creado y firmado)».
- **La respuesta a un dato que ya no existe se conserva.**
- **No cambian:** las completadas en campo, las cerradas y las canceladas.
- **No se toca:** `revision`.
- **El comando `repuntar_plantilla` sigue siendo el conservador:** mueve solo lo que nadie empezó.
- **Verificado:** se probó con una orden en sitio con respuesta válida, una con un «No aplica» que la nueva versión no acepta, una completada y una sin empezar: 126 en verde. Vitest del aviso: 29/29, con las pruebas nuevas vistas fallar primero.

**Lo que cambió la revisión independiente, antes del push.** Su veredicto fue «no se puede desplegar tal como está», todo medido. **Esto afectaba también a la opción 1 ya desplegada y al comando de noviembre:** una orden «sin empezar» para el servidor puede tener respuestas sin subir en el teléfono.
- **C1: el lote entero se rechazaba.** Si el teléfono tenía sin subir una respuesta que la versión nueva ya no acepta, el servidor rechazaba **todo el lote** de esa orden. El teléfono reintentaba para siempre, sin decir por qué, y el «completar» nunca salía.
  - **Arreglo:** `GuardarDatosTrabajoView` acepta lo que era válido en una **versión anterior** del mismo tipo (`validador.rescatar_de_versiones_anteriores`). Lo que no fue válido nunca se sigue rechazando.
- **C2: lo mismo con una foto** de un requisito quitado.
  - **Arreglo:** el registro acepta un requisito de una versión anterior. El cierre exige solo los de la vigente.
- **I1: completar sin señal con el formulario viejo.** Una orden terminada así figura «en sitio» en el servidor, se mueve, y su «completar» se rechazaba por un obligatorio nuevo. El usuario: «arreglalo».
  - **Arreglo:** `verificar_checklist_de_la_orden` acepta lo que cumple una versión **por la que la orden pasó** (el `de` de cada `plantilla_actualizada` de la bitácora). La app no deja finalizar si falta algo del formulario que tiene: si cumple la de antes, se hizo con esa. Lo usan «completar» y la revisión del cierre.
- **I2: lo borrado no dejaba rastro.**
  - **Arreglo:** cada orden movida deja en su bitácora un evento `plantilla_actualizada` con `de`, `a` y lo `quitadas` **con su valor**.
- **I3: un fallo a mitad dejaba órdenes sin mover para siempre.** Reintentar decía «No había cambios».
  - **Arreglo:** guardar mueve **siempre**. Es idempotente.
- **Menores, pendientes:**
  - el aviso no tiene tope si son cientos de órdenes;
  - el editor no advierte **antes** de guardar que se van a borrar respuestas;
  - una orden devuelta para corregir, cuyo requisito devuelto se quitó, deja de exigirlo.
- **Verificado:** `test_cambio_de_version_no_traba` (C1, C2 e I1, con sus controles: lo que nunca fue válido sigue rechazado, y una orden que no cambió de versión sigue exigiendo el obligatorio). `test_c_` y `test_c2_` de `test_plantillas_editables` cubren I2 e I3. Todas vistas fallar primero.

### 8.66 DECISIÓN — El titular del contrato se elige antes de la foto de la cédula, y el contrato sale con lo que esa foto dice (04/12/2026)

**El pedido.** El usuario: «en la app poner el botón de a nombre de otra persona afuera, antes de poner la cédula, porque si es a nombre de otra persona se monta la cédula y lee los datos y genera el precontrato con esos nuevos datos montados en las fotos». Aprobó el diseño. La ficha es `SPEC/objetivos/titular-desde-la-cedula.md`.

**Cómo vive.**
- **La tarjeta «Titular del contrato»** sale en el paso de la foto marcada `cotejar: documento`, arriba de esa foto. Si la plantilla no marca ninguna, sale en el paso del botón del contrato. En una orden sin contrato no sale. Tiene dos opciones: «Quien pidió el servicio» (con el nombre del cliente) y «Otra persona».
- **La elección se recuerda por orden en el teléfono:** tabla `local_titular_del_contrato`, base local v33. Se borra con el cierre de sesión como las demás tablas de `(org_id, profile_id)`.
- **El contrato abre en «otra persona»** si no había contrato. Nombre, apellido y documento se leen de la foto de la cédula (`lib/core/cotejo/datos_de_la_cedula.dart`) y van **solo a los campos vacíos**, con la fila «Leído de la cédula: revisalo». Es una propuesta, no un dato confirmado.
- **Se lee en el teléfono, sin modelo y sin terceros:** es el mismo texto que ya lee el cotejo de §8.63.

**Lo que cambió la revisión independiente.** Cuatro Important, cada uno con su prueba vista fallar primero:
- **El verde se confirmaba solo.** Lo leído, comparado contra la misma foto, siempre decía «Coincide con la cédula» y tapaba el «revisalo». Ahora ese aviso no sale mientras el campo diga lo que se leyó. Si el técnico lo cambia, la foto lo vuelve a cotejar.
- **Un OCR desordenado ponía un nombre como apellido.** Con los dos valores antes de los dos rótulos, «CARLOS ANDRES» salía como apellido. Ahora, si las líneas no vienen en el orden exacto de la cédula (amarilla: valor arriba del rótulo; digital: abajo, con el rótulo en inglés en la misma línea o en la siguiente), los dos quedan vacíos. **Un nombre en el campo equivocado es peor que un campo vacío.**
- **El número se tragaba un número suelto:** de `NUMERO 72.111.222 12` salía `7211122212`. Ahora solo se aceptan espacios entre grupos de tres dígitos.
- **«Antes de la cédula» no estaba medido.** La tarjeta salía en el paso del botón, aunque la foto estuviera en otro. Ahora va en el paso de la foto. Además, si se elige «Otra persona» con la foto ya tomada, la tarjeta pide rehacerla: esa foto puede ser la de quien pidió el servicio.

**Menores, pendientes:**
- Si la escritura de la elección falla, no se avisa. Al volver a abrir la orden aparece «Quien pidió».
- Con el contrato ya hecho, la tarjeta se puede tocar pero no tiene efecto, y no muestra el titular real.
- Una foto tomada con el contrato abierto no se relee hasta volver a abrirlo.
- No hay prueba que actualice una base local v32 real a v33. Solo está probada con la fuente falsa.

**VERIFICADO:**
- `datos_de_la_cedula_test` 12/12, `contrato_screen_test` 32/32, `instalacion_en_la_ejecucion_test` 21/21.
- Suite completa de la app: 463 de 466. Los tres rojos son de e2e: e2e_jornada pasa sola dos veces; e2e_002 falla 1 de 3 también en la base `4abbf286` y en esta rama, después de borrar su base de prueba vieja.
- Una mutación sobre una copia montada, sin tocar el worktree, apagó el aviso de rehacer la foto, y su prueba murió.
- `flutter analyze`: solo la advertencia previa de `respuestas!`.

**LAS AUTORIZACIONES DE LA PERSONA NUEVA, EN UNA LEYENDA AL FIRMAR (04/12/2026).**
- **Qué pidió el usuario, al probar la 1.0.44:** «quitar los botones de autorización y consulta de datos».
- **Por qué no se quitaron sin más:**
  - El servidor rechaza el contrato a nombre de otra persona sin el habeas data.
  - El PDF es el consentimiento de esa persona (Ley 1581).
- **Opciones que se le dieron:**
  - leyenda con las dos autorizaciones;
  - leyenda solo con el habeas data;
  - quitarlas del todo, que exigía cambiar el servidor y dejaba el PDF sin autorización.
- **Qué eligió:** la leyenda con las dos.
- **Qué hace ahora la app:**
  - En lugar de las casillas, arriba de la firma dice «Al firmar, esta persona:» y lista los textos que manda el servidor, con el nombre de la empresa.
  - Envía las dos autorizaciones como aceptadas.
- **Consecuencia:** las centrales de riesgo pasan de opcionales a incluidas en la firma.
- **El servidor no cambia.** El PDF sigue diciendo «aceptadas por el suscriptor al firmar».
- **Verificado:**
  - `contrato_screen_test`: 32/32. La prueba se cambió a la conducta nueva (sin casillas, la leyenda, se firma sin tocar nada, las dos en `true`) y se vio fallar antes del cambio.
  - Con `instalacion_en_la_ejecucion_test`, 53 en verde.
  - `flutter analyze`: sin avisos.

**PROBADO EN CAMPO CON LA 1.0.44, Y LO QUE CAMBIÓ (04/12/2026).** Del contrato, la app solo llenó el documento. Nombre y apellido salieron vacíos.

*Causas medidas en las fotos reales:*
- La cédula digital rotula «Apellidos» y «Nombres» solo en español, con el valor debajo. La regla esperaba «/ Surnames» y la leía como amarilla.
- El reverso trae la franja de máquina (`APELLIDOS<<NOMBRES`), que nadie leía.
- En el recibo, rótulos y valores van en dos columnas, y el lector devuelve bloques, no renglones.

*Qué cambió:*
- **Renglones por posición** (`lib/core/cotejo/renglones.dart`). Se gira al sentido de lectura de la **mayoría** (por largo, ±15°). Lo que va en otro sentido, como la marca de agua de la cámara o un texto vertical al margen, sale aparte. Dos piezas a la misma altura se unen con dos espacios, para que el cotejo no pegue números vecinos. Si las esquinas no son coherentes, se usa el texto del lector como antes.
- **La cédula:** valor debajo cuando el rótulo va con minúsculas. Si el frente no se lee, sirve de respaldo la franja del reverso. Las marcas que el español no usa sobre una letra («DIAŹ») vuelven a la letra.
- **El recibo propone su dirección:** «El recibo dice: …» y «Usar la del recibo». Vale la «Dirección» que sigue al nombre del cliente, sin «electrónica» ni «de cobro», hasta la columna de al lado. Usada, dice «Tomada del recibo: revísala» y no se da por confirmada con la misma foto.
- **«Quien pidió el servicio» nombraba al cliente de paso de la orden**, el de los tickets de prueba. Ahora el nombre sale del borrador del contrato, que viene de la solicitud. Sin señal, va sin nombre.
- **Con la firma en WispHub**, la leyenda dice «Al confirmar el contrato, esta persona:».

*La revisión independiente encontró:*
- **Critical:** la marca de agua derecha sobre la cédula atravesada torcía el giro y volvía a dejar los nombres vacíos.
- **Important:**
  - números vecinos pegados;
  - la dirección de la empresa tomada como la del cliente;
  - «al firmar» con la firma en WispHub.

Cada uno tiene su prueba, vista fallar primero.

*Sin verificar:* la convención de esquinas de ML Kit en una foto girada. No se puede correr ML Kit fuera del teléfono. Las pruebas arman las esquinas en el sentido de lectura. Si en el equipo vinieran de otra forma, a 90° la guarda devuelve el texto de siempre. A 180° los nombres quedan vacíos, que es el lado seguro.

*Menores, pendientes:*
- En la franja de máquina, un `<` leído como `K` pasa como letra.
- Cambiar la foto del recibo no limpia «Tomada del recibo».
- Una línea sin esquinas se pierde del texto armado.

*Verificado:*
- `renglones`, `datos_de_la_cedula`, `datos_del_recibo` y `contrato_screen`: 64 en verde.
- `instalacion_en_la_ejecucion` y `ejecucion_pantalla`: 70.
- Suite completa: solo los e2e de varianza conocida. e2e_003 y e2e_jornada pasan solas; e2e_002 falla 1 de cada 2 o 3 también en la base.

### 8.67 DECISIÓN — El técnico de la ficha del cliente en el proveedor: la oficina elige una vez qué usuario es cada técnico (28/11/2026)

**Qué pidió el usuario.** Mostró la ficha de un cliente recién instalado en WispHub, con «Técnico: admin@rapilink-sas» (la cuenta de la API), y preguntó: «esta parte que registre el técnico, ¿se puede poner?». Eligió el diseño: «sí, hazlo así, con la oficina eligiendo».

**Qué se midió antes** (prueba vigilada autorizada por el usuario sobre el servicio de prueba 5832, con respaldo y diff campo por campo contra un `GET` aparte):
- `GET /api/staff/` da 34 usuarios `{id, nombre, username, email}`.
- El técnico de la ficha se lee `{"id", "nombre"}`, igual en el detalle y en la lista por IP, que es la que lee el motor al completar.
- `PUT {"tecnico": {"id": 999999999}}` dio **200 y no cambió nada**: lo descarta en silencio. En el ticket, el mismo valor da 400.
- Con un usuario real, 200, y **solo cambió el técnico**.
- Al restaurarlo, la ficha quedó idéntica al respaldo.

El detalle quedó en la skill `wisphub-api`.

**Qué se decidió.**
1. **La oficina elige una vez** qué usuario de WispHub es cada técnico de campo, en Programación → El contrato de instalación → «El técnico en la ficha de WispHub».
   - Hay una fila por técnico de campo: las personas de campo activas con cuenta, más los líderes de cuadrilla.
   - La lista de usuarios la da el motor, solo con id y nombre.
   - Se marca como «sugerido» el usuario con el mismo nombre, pero no se elige solo.
   - Se guarda en `ConfiguracionDeContrato.tecnicos_en_el_proveedor` (migración 0076; se escribió como 0069 y se renumeró al mezclar con las 0069–0075 que llegaron el 05/12/2026).
   - Si el motor no puede leer la lista, la tabla no se muestra y el guardado no la toca, igual que la del ancho de banda.
   - La pantalla no espera esa lista para pintarse: llega después, con plazo de 15 s (CLAUDE.md §3.4).
2. **Al completar la ficha del cliente activado** viaja el usuario del **técnico principal** de la orden (`tecnico_en_el_proveedor.usuario_del_tecnico`). Va en el mismo `PUT` que el costo, el serial, el precinto y la caja, como `{"id": N}` (`ParametrosDeCompletar.por_referencia`). Un técnico sin usuario elegido no viaja, y su ficha queda como hasta hoy.
3. **El motor comprueba el usuario contra la lista del proveedor antes de escribir.** Como WispHub descarta en silencio un id que no existe, sin esa lectura la ficha quedaría sin técnico y el pedido se reintentaría hasta rendirse.
   - Si el usuario ya no está, o la empresa no conectó la lista, se completa lo demás. Vuelve el aviso «Sin el técnico: …», que queda en `completar_detalle`.
   - Si la lista no se puede leer, el resultado es «no se pudo comprobar» y no se escribe nada.
4. **Configuración:** una herramienta nueva que lista el personal (`lista_personal`, `GET /api/staff/`), de solo lectura y de ningún agente, y `tecnico` en `parametros_de_completar`.

**VERIFICADO:**
- motor: `test_completar_cliente` §6 (27 casos):
  - el técnico viaja por referencia y por la puerta humana, y antes se lee el personal;
  - si ya lo tiene, no escribe;
  - un usuario que no está no viaja, se avisa, y si era lo único no se escribe nada;
  - sin poder leer la lista, cero escrituras;
  - el personal sale sin correo ni usuario;
  - el esquema y las rutas.
  - Mutación: sin la comprobación, 4 casos fallan, con el mismo «en curso» para siempre que daría WispHub.
  - La guarda de arquitectura, el alta, el editor y la ONU siguen en verde.
- backend: `test_tecnico_en_el_proveedor` (12):
  - la lista de técnicos de campo;
  - la tabla se valida, rechaza cuentas de otra empresa y un guardado sin ella no la borra;
  - viaja el del técnico principal y no el de un ayudante;
  - el aviso del motor queda anotado.
  - Mutación: sin `tecnico` en lo que viaja al motor, la prueba de la cadena falla.
  - Las 9 suites de contrato e instalación: 276 en verde.
- web:
  - `tecnicos-en-el-proveedor.test.js` (13): la sugerencia sin tildes ni mayúsculas y sin adivinar entre dos parecidos; una fila de baja no desaparece; lo que dibuja la tabla.
  - Más la carga y el guardado de Programación: 97 en verde.
  - `svelte-check` sin errores nuevos.

**NO VERIFICADO:**
- la configuración de producción: la herramienta nueva y el técnico en `completar` hay que escribirlos en `tenant_config`;
- una instalación real con el técnico en la ficha.

**Verificado después (05/12/2026):**
- La configuración de producción quedó en la v438, con la lista del personal y el técnico en `completar`.
- La oficina eligió los 5 técnicos en Programación → Configuración; los 5 usuarios existen en WispHub.
- Falta ver una instalación real con el técnico en la ficha.

### 8.68 DECISIÓN — El modo entrenamiento de las fotos: una persona le dice al evaluador si la foto estaba bien, y puede enseñarle por qué (05/12/2026)

**Qué pidió el usuario.** Practicaba en su Dexter local con el evaluador de fotos, sobre la OT #24. Preguntó: «cómo hago en modo entrenamiento para que sepa que una foto está bien». Dos de sus fotos pedían «una mirada» y no había cómo contestarle al evaluador.

Lo que «no lo dejaba seguir» no era el evaluador. En su Dexter local la instalación nunca se crea en el proveedor (protección contra efectos externos), así que «Aprobar y activar» nunca se habilita. Los «?» de la revisión son avisos y no bloquean.

**Lo que ya existía y se usó.**
- `AnalisisDeEvidencia` tenía reservado desde el 31/10/2026 el origen `persona`. Una corrección es una fila nueva, nunca un UPDATE, para tener el par con el que medir si acierta. Nada lo escribía (SPEC `inspeccion-visual-de-evidencias.md`, H6).
- «Probar con esta foto» y «Guardar en la plantilla» ya afinaban la instrucción de cada foto desde la revisión.

**Qué se decidió.**
1. **«✓ Está bien» y «✗ Está mal»** en cada foto que Dexter miró, en Instalaciones → la tarjeta → «Entrenar a Dexter con estas fotos». Las privadas (cédula, recibo) no se miran y no aparecen.
   - Si coincide con lo que dijo el evaluador, se guarda de una.
   - Si lo contradice, pide en una frase por qué.
2. **La corrección vale en la revisión**: es la última fila con texto (`la_que_vale`). Una foto marcada «Está bien» deja de pedir una mirada, y una marcada «Está mal» la pide. El texto que se muestra sigue siendo el del evaluador; la corrección va aparte, con quién la hizo.
   - **Las marcas que el código lee de la foto se leen siempre del evaluador, nunca del texto de la persona** (`correccion_de_foto.texto_para_las_marcas`): «Está bien» las saca; «Está mal» las deja como estaban. Lo encontró la auditoría del mismo día: confirmar con «✗ Está mal» una imagen que el evaluador ya había señalado como de catálogo (o como «no es lo que se pidió») le quitaba la marca, y con ella la devolución automática. Decir que está mal la dejaba mejor parada que no decir nada.
   - La razón de una persona tampoco cuenta como lectura del medidor (`revision_del_cierre._lecturas_de_la_foto`) ni como un intento de mirar la foto (`tasks._intentos_por_evidencia`).
3. **Cuánto acierta**, por foto de la plantilla (`correccion_de_foto.como_va`): de las fotos corregidas, en cuántas el evaluador ya había dicho lo mismo. Las falsas alarmas y las que se le pasaron se cuentan aparte, porque se arreglan distinto.
   - Se calcula solo si la orden tiene alguna corrección (CLAUDE.md §3.4: Programación revisa una vez por orden terminada).
   - Al corregir, la ruta devuelve el conteo.
4. **«Enseñarle»**: la razón queda como una **lección** de esa foto, con su examen antes de guardarla (§8.69, del mismo día).
   - Lo primero que se construyó —sumar la razón al final de lo que la plantilla pide de esa foto y probarla con esa sola foto— no llegó a desplegarse: la primera práctica mostró que así se arreglaba una foto y se podía romper otra sin que nadie lo viera.
   - «Probar con esta foto» devuelve también si Dexter seguiría dudando (`dudaria`), con las mismas reglas que al guardar.
   - Una corrección sola no cambia ninguna instrucción ni crea ninguna lección.
5. **Las marcas del evaluador** («MUESTRA:», «ATENCION:», «CATALOGO:») se quitan de la razón, para que el código no las lea como si las hubiera escrito el modelo. También con los dos puntos repetidos o pegadas a otra letra («MUESTRA:: no», «_MUESTRA: no»), que la primera versión dejaba pasar.
6. **Una imagen de catálogo no se enseña a dejar pasar.** Lo encontró la primera práctica del usuario.
   - Marcó «Está bien» una medición de potencia que era una imagen de producto bajada de internet. El evaluador lo había dicho: «recortado sobre fondo blanco: imagen de producto».
   - La frase que propuso para enseñarle («se pide foto de la potencia y el técnico muestra el power meter») hacía que Dexter ya no dudara. Habría aprendido a aceptar fotos descargadas.
   - Ahora la revisión dice por qué dudó (`evaluador_por_que`: catálogo, no es lo pedido o atención). Al marcar «Está bien» una de catálogo, la pantalla avisa, y no ofrece «Enseñarle»: la marca vale solo para esa foto.

**Lo que no es.** No es un dataset para entrenar un modelo (`analisis_de_evidencia.py`): es el registro operativo de quién miró la foto y qué dijo. El modelo no se reentrena. Aprende por lo que la plantilla le pide de cada foto y por las lecciones que viajan con ella (§8.69).

**VERIFICADO:**
- backend: `test_modo_entrenamiento_fotos` (24, con lo que sumó la auditoría):
  - la corrección es una fila nueva y la del evaluador queda intacta;
  - cómo cuenta cada caso, y que cuenta la última corrección;
  - las marcas no se cuelan, tampoco con los dos puntos repetidos ni pegadas a otra letra (6 formas);
  - confirmar con «Está mal» una imagen de catálogo o una foto de otra cosa deja igual lo que el código lee de ella (`_fotos_de_catalogo`, `_fotos_que_muestran_otra_cosa`, `_evidencias_para_revisar`, `punto_de_la_revision`), y «Está bien» lo saca;
  - la razón de una persona no es una lectura del medidor ni un intento de mirar la foto;
  - las puertas: privada 409, veredicto inválido 400, sin gestión 403, otra empresa 404;
  - marcada bien deja de pedir una mirada y se ven las dos voces;
  - sin correcciones no se cuenta;
  - por qué dudó (catálogo, no es lo pedido, atención), y que la revisión lo dice. Con las fotos reales de la OT #24, la medición bajada de internet sale «catálogo».
  - Mutación: invertir el veredicto hace fallar 6 de las 10 primeras.
  - Las 4 suites de la revisión y las fotos fallan en las mismas 43 pruebas con y sin el cambio, todas por `contains lookup is not supported` (SQLite).
  - La revisión completa de la OT #24 corrió en PostgreSQL (base local).
- web:
  - `entrenar-foto.test.js`: lo que dijo Dexter, contradecirlo, cuánto acierta, lo que dibuja, y que a una de catálogo no se le ofrece enseñarle (la suite se rehízo con las lecciones; su cuenta está en §8.69);
  - la ruta `correccion` (4): solo viajan el veredicto y la razón, y las puertas;
  - la tarjeta de Instalaciones dibuja la sección solo con fotos miradas;
  - `svelte-check` sin errores ni avisos nuevos.

**NO VERIFICADO:**
- el uso real en la pantalla, que el usuario prueba en su Dexter local;
- llevar a producción las instrucciones que se enseñen en local (hoy se guardan en la plantilla de la base donde se enseñaron).

### 8.69 DECISIÓN — Las lecciones de las fotos y su examen: lo que una persona le aclara al evaluador vale para todas las fotos de ese tipo, y no se guarda si daña una que ya acertaba (05/12/2026)

**Qué pidió el usuario.** Después de la primera práctica con el modo entrenamiento (§8.68): «quiero lograr que el supervisor lea bien las fotos y si pasan según el entrenamiento que se le da no vuelva a repetir ese mismo error y las fotos le sirvan de contexto para futuros casos». Y que lo aprendido en local llegue a producción sin repetir el entrenamiento.

**Lo que pasaba, medido ese día.**
1. Una corrección («Está bien» / «Está mal») arreglaba esa foto y nada más: la siguiente foto del mismo tipo no se enteraba.
2. Lo único que cambiaba cómo mira el evaluador era reescribir a mano la instrucción de la plantilla (400 caracteres), y se probaba contra **una** foto. La misma foto de «Entrada de la fibra» (mismo sha256) pasó sin dudas en la OT #27 y con dudas en la OT #28. El usuario: «ya lo probé y guardé y nada, sigue dudando».
3. Cada orden congela su versión de la plantilla: una instrucción afinada hoy no llega a las órdenes ya creadas.
4. En producción (solo lectura, 7 días hasta el 05/12/2026): el evaluador miró 92 fotos de 13 instalaciones y dudó de 77.

**Qué se decidió.**
1. **La lección.** La razón que la persona escribe al corregir se guarda por foto de la plantilla (empresa + tipo de trabajo + requisito) en `campo_leccion_de_foto`, y viaja con **cada** foto de ese tipo, después de lo que pide la plantilla (`inspeccion_visual.pie_para_el_modelo`).
   - No toca la plantilla ni publica una versión: vale también para las órdenes ya creadas.
   - El técnico no la ve: «qué se pidió» en la app sigue saliendo de `que_tenia_que_mostrar`, sin lecciones.
   - No se edita: se quita y se enseña otra. Tope de 8 vigentes por foto, porque muchas juntas se pisan y cada una encarece cada mirada.
   - Si la persona escribe ella misma «no es motivo para dudar: …», el encabezado no se repite.
   - **No lleva datos de un cliente.** Una lección nace mirando la foto de una casa y después viaja con las fotos de todas. Lo que tiene forma de teléfono, documento, correo, enlace, dirección con numeral o coordenadas se rechaza al probar y al guardar (`trae_un_dato_personal`); se rechaza y no se tapa, para que lo que la persona ve sea lo que Dexter lee. Un nombre o una dirección escritos en prosa no se reconocen por su forma: eso lo avisa la pantalla y no es garantía de código.
   - **No se enseña con un documento privado** (cédula, recibo): Dexter no los mira, tampoco para examinar una lección.
2. **El examen, antes de guardar** (`leccion_de_foto.examinar`). Cada foto que una persona corrigió es una pregunta de la que se sabe la respuesta.
   - Primero la foto que se enseña, sola: si con la lección el evaluador no dice lo que dijo la persona, no se sigue (una sola llamada al modelo).
   - **Tiene que decirlo dos veces.** Medido con el modelo real: la misma lección sobre la misma foto no lo convenció en una mirada y sí en la siguiente. Una lección que pasa por suerte queda «aprendida» y el error vuelve.
   - Después, las otras fotos corregidas de ese tipo (vale la última corrección de cada una; hasta 10, las más recientes) se vuelven a mirar con la lección, una vez cada una.
   - **Las imágenes de catálogo de ese tipo entran «de guardia»** (hasta 3), las haya corregido alguien o no: con la lección puesta el evaluador tiene que seguir reconociéndolas.
   - **«Sigue dudando» no alcanza** cuando el evaluador había señalado la foto como de catálogo o como «no es lo que se pidió» y la persona confirmó que estaba mal: tiene que seguir diciendo eso. Esas dos marcas devuelven la orden solas; «pide una mirada» no.
   - **Lee más estricto que producción.** Una respuesta sin su línea `ATENCION` (cortada, o «no puedo analizar esta imagen») en producción se lee como «no duda», para no frenar un trabajo; en el examen no cuenta: no se sabe qué dijo.
   - Solo las que fallan se vuelven a mirar. Una foto «se dañó» solo si falla dos veces; si la segunda vez acierta queda «en el límite»; si la segunda mirada no vuelve, no se sabe, y no se la acusa. Si el evaluador no la acertaba pero ya había lecciones guardadas, se mira también sin la nueva: si así acierta, la que la rompe es la nueva.
   - No se puede guardar si alguna se dañó o si alguna no se pudo mirar: lo no mirado no cuenta a favor. Una foto cuyo archivo no se pudo leer sigue siendo una pregunta, sin respuesta; lo único que se saltea es un documento privado.
   - Un solo plazo de 90 s para las dos pasadas, 4 miradas a la vez; cada mirada mira el reloj antes de salir, y agotado el plazo no se manda ninguna más (se cobraría igual). Solo la espera del motor va en otro hilo; todo lo que lee de la base o del disco se hace antes, en el hilo de la petición.
   - El examen no escribe ningún análisis: volver a mirar una foto no cambia lo que la revisión de su orden dice de ella.
3. **Sin examen aprobado no se guarda, y eso es de código** (PRD §7.4). «Probar la lección» devuelve un pase firmado (20 minutos) atado a la foto, la persona, el texto y las lecciones vigentes. «Guardar» solo recibe el pase: ni el veredicto ni el texto viajan desde la pantalla. Al guardar se repiten las puertas con la fila del tipo de trabajo bloqueada, y si las lecciones cambiaron entre probar y guardar responde 409.
4. **Una imagen de catálogo sigue sin poder enseñarse a dejar pasar** (§8.68, punto 6), y son tres cosas: la puerta del backend sobre la foto con la que se enseña (`puede_ensenarse`), las de guardia del examen —porque con *otra* foto del mismo tipo se podía enseñar «el fondo blanco no es motivo para dudar»—, y el bloque de lecciones, que le dice al modelo que nada de eso cambia la línea `CATALOGO`. Las dos primeras son de código; la tercera es guía.
5. **Dónde.** Instalaciones → la tarjeta → «Entrenar a Dexter con estas fotos»: «Lo que Dexter ya aprendió de «…»» con «Quitar», y «Enseñarle» → «Probar la lección» → «Guardar la lección». Roles de gestión. La lista se pide al abrir la sección, no con la revisión: la revisión no suma una consulta por orden (CLAUDE.md §3.4).

**Qué garantiza el código y qué no.** Una lección es guía para el modelo, no garantía: lo que decide sigue siendo el texto que el modelo escribe, leído por código (`_pide_atencion`, `muestra_lo_pedido`, `es_de_catalogo`), y el modelo varía de una mirada a otra con la misma foto. «Que no repita el error» queda así: el error corregido se convierte en pregunta de examen de toda lección futura de esa foto. No es una promesa de que el modelo no vuelva a equivocarse con una foto nueva.

**Lo que encontraron las dos revisiones del mismo día, antes de integrar** (privacidad y auditoría independiente; CLAUDE.md §11.2), y qué se hizo.
- *Privacidad:* una lección podía llevar un teléfono o una dirección a las fotos de todos los clientes, y se podía enseñar con una cédula → las dos puertas del punto 1. El nombre de la fila (`__str__`) traía el texto libre → ya no. Las respuestas de las cuatro rutas van con `no-store`. Si «Guardar» o «Quitar» no contestan a tiempo, la pantalla ya no afirma «no se guardó nada»: dice que no se sabe y pide volver a abrir.
- *Auditoría:* (a) la corrección de una persona tapaba las marcas del evaluador (§8.68, punto 2); (b) el examen contaba «sigue dudando» como acierto aunque dejara de decir «catálogo»; (c) una respuesta sin marcas contaba a favor; (d) la puerta de catálogo miraba solo la foto con la que se enseña; (e) una foto que no se pudo preparar desaparecía del examen, que salía más corto y aprobado; (f) la limpieza de marcas de la razón se saltaba con «MUESTRA:: no»; (g) «cuánto acierta» leía todas las correcciones de la empresa → ahora las 300 más recientes; (h) la mirada «sin la nueva» se hacía para todas las fotos: el doble de llamadas, y una sola mirada con ruido decidía si un daño real era «ya fallaba» → ahora solo para las que fallan. Todas corregidas, cada una con su prueba.

**Límites conocidos, sin resolver.**
- **El examen se puede repetir las veces que se quiera**, y el modelo varía de una mirada a otra. Pedir que acierte dos veces lo hace más difícil, no imposible: una lección floja puede terminar pasando a fuerza de reintentos. Cada intento se cobra, y el tope de gasto de la empresa es el único freno.
- **«Si algo de esto contradice lo anterior, vale esto»** se le dice al modelo siempre, también frente a una instrucción de la plantilla escrita *después* de la lección. Quien afine una instrucción tiene que mirar las lecciones de esa foto; la pantalla las muestra juntas en el entrenamiento, no en Programación.
- **Un nombre o una dirección en prosa** dentro de una lección no se detectan.
- Lectores de marcas, de antes de este cambio: `ATENCIÓN:` con tilde no lo lee el lector de producción (cae a las palabras de respaldo), y `CATALOGO:` solo se lee al principio de un renglón. El examen hereda las dos reglas.
- `analisis_para_el_tecnico` le serviría al técnico la razón de una corrección como si fuera lo que vio Dexter; hoy nada en la app lo consume.
- `comparar_calidad_vision` mide el modelo sin lecciones.

**Lo que no es.** No se entrena ningún modelo ni se arma un dataset. Las mismas fotos se vuelven a mostrar al mismo proveedor, con el mismo propósito, que es lo que «Probar con esta foto» ya hacía. El texto de la lección es texto libre de una persona de la oficina y viaja por el mismo campo que la instrucción de la plantilla.

**Lo que queda fuera, a propósito.**
- **Llevar a producción lo aprendido en local.** Las lecciones viven en la base donde se enseñaron. Lo pendiente: enseñar una vez con las fotos reales de producción (allí están las 77 de las que dudó), y un paquete para pasar lecciones de una base a otra.
- **Fotos de ejemplo como contexto** (mandar junto a una foto nueva otras ya corregidas). El evaluador recibe una imagen por llamada; hay que medir primero si el modelo acepta varias y cuánto cuesta, y pasa fotos de otras casas junto a la de un cliente: exige revisión de privacidad antes de construirse.

**Costo, medido.** Una mirada: 3,5 s y ~3.300 tokens en promedio (05/12/2026; miradas sueltas de 5, 20 y 38 s). Un examen de 10 fotos con el modelo real: entre 12 y 33 s. Una prueba hace 2 miradas de la foto que se enseña y una por cada foto del examen (hasta 10 corregidas y 3 de guardia); solo las que fallan se miran otra vez, hasta dos veces más cada una. El plazo de la web para «Probar» (170 s) cubre el del backend: hasta 60 s la foto que se enseña y 90 s el examen. Las miradas del examen esperan más que una de producción (45 s): en el log del motor, con una imagen de catálogo el modelo tardó 52,6 y 55,8 s y contestó bien; cortada a los 45, la foto salía «no se pudo mirar» y había que repetir —y pagar— el examen entero (pasó dos veces seguidas). Además, la mirada que no vuelve se repite una vez si queda tiempo.

**VERIFICADO:**
- backend, `test_lecciones_de_foto` (50) y `test_modo_entrenamiento_fotos` (24), 74 de 74:
  - la lección viaja con la foto y no se le muestra al técnico; no viaja la de otra foto, la de otra empresa ni la quitada; leerlas es una consulta por mirada; si no se pueden leer, la foto se mira igual;
  - **lo que sale hacia el motor lleva la lección**: corre el `_preguntar` real y lo único falso es la red; se afirma el cuerpo de cada `POST` (el pie, la foto, la empresa y cuánto espera cada mirada);
  - una lección que rompe una foto ya corregida no se puede guardar, y la rota se miró dos veces antes de decirlo; el examen no escribe análisis;
  - una que no rompe nada se guarda, y una foto nueva de ese tipo, en otra orden, ya no pide una mirada (`tasks._mirar_y_anotar`);
  - si la foto que se enseña no cambia, una sola llamada; tiene que convencer dos veces; la que varía queda «en el límite»; lo que arregló una lección anterior también se cuida (si la nueva la rompe, «se dañó»; si la anterior no la había arreglado, «ya fallaba»), y las que no fallan se miran una sola vez;
  - una respuesta sin su marca no cuenta a favor, ni en una foto del examen, ni en la foto que se enseña, ni en su confirmación;
  - las de catálogo quedan de guardia —corregidas o no, y solo las de la empresa— y «sigue dudando» no alcanza: si deja de decir «catálogo» o «no es lo pedido», se dañó;
  - una foto que no se pudo preparar sigue siendo una pregunta; lo que no se pudo mirar no cuenta a favor; si la segunda mirada no vuelve no se la acusa; la que no volvió se repite una vez, y si esa única mirada falla no alcanza para decir «se dañó»; sin tiempo no se manda ninguna mirada, tampoco en medio de la tanda;
  - las puertas: sin corrección, sin mirar, catálogo, razón corta (también si es solo el encabezado), veredicto inválido, dato de un cliente (12 ejemplos: 7 que sí y 5 medidas o modelos que no; también con un pase bien firmado), documento privado, sin tipo de trabajo, sin gestión 403, otra empresa 404, y ninguna le paga al modelo;
  - sin pase no se guarda: vacío, firma rota, de otra foto, de otra persona, vencido, y con las lecciones cambiadas (409); el mismo pase no guarda dos veces; el tope;
  - quitarla y que el evaluador deje de recibirla; la lista de una orden sin una consulta por lección.
- **mutaciones** (romper a propósito cada arreglo y ver que su prueba falle): 11, en dos tandas. En la primera fallaron 8 pruebas y en la segunda 5 —las que apuntaban a esas mutaciones— y pasaron todas las demás; los archivos se restauraron byte a byte. Las 11: la lectura estricta, «sigue dudando» alcanza, sin las de guardia, la no preparada desaparece, la mirada no mira el reloj, la lección no sale hacia el motor, la que no volvió no se repite, las marcas se leen de la última fila, la corrección cuenta como intento, la limpieza de marcas vieja, y sin la puerta del dato personal.
- **en PostgreSQL** (base de pruebas aparte en el servidor local, `crm.test_settings_postgres`): las dos suites y 13 vecinas que leen las marcas de las fotos o corren la revisión, **277 de 277**. En SQLite, 71 pruebas de esas vecinas fallan: 67 por `contains lookup is not supported` (`revision_del_cierre._medicion`, de antes de este cambio) y 4 con otro mensaje, que en PostgreSQL pasan; las cuatro vecinas que no pasan por ahí dan 45 de 45 también en SQLite.
- web: `entrenar-foto.test.js` (28) y `lecciones-de-foto.test.js` (17: qué llega al backend por cada una de las cuatro rutas, las puertas, y que «Probar» espera 170 s y las demás 20), con la tarjeta de Instalaciones y las rutas vecinas: 98 de 98. `svelte-check`: 260 errores y 41 avisos, los mismos que antes del cambio.
- con el modelo real y PostgreSQL (base local), dentro de transacciones que se deshicieron:
  - la cadena por las rutas, repetida con el código final: listar → probar → guardar → otra orden la recibe → el mismo pase otra vez (409) → quitar. Una foto de la OT #29 de la que el evaluador había dudado dejó de dudar con la lección puesta; el técnico no la ve; al quitarla deja de viajar;
  - tres lecciones contra las fotos locales: una acertó en la primera mirada y no en la confirmación (no se pudo guardar, examen de 10 fotos sin daños); otra no cambió su foto (una sola llamada, sin examen); la tercera hacía cambiar otra foto, y el examen la nombró y no dejó guardar;
  - las de guardia: la consulta encuentra en PostgreSQL las imágenes de catálogo de «Medición de potencia» (la expresión regular de SQLite no es la de PostgreSQL), y con una lección puesta el evaluador siguió marcando las dos como de catálogo. Las dos primeras corridas quedaron en «no se pudo mirar 1 foto» porque una mirada tardó más de 45 s; con la espera nueva, la misma corrida terminó completa en 81 s y dejó guardar;
  - al terminar no quedó ninguna lección ni corrección nueva (12 correcciones y 0 lecciones, antes y después).
- **en la pantalla, por el usuario, en su Dexter local (06/12/2026)**, con la app en el teléfono y cinco instalaciones de prueba (OT #29 a #33):
  - guardó cuatro lecciones desde «Entrenar a Dexter con estas fotos», todas «está bien»: cómo se acomodó la fibra (OT #30), entrada de la fibra (OT #31), precinto y caja cerrada (OT #33). Cada texto se probó antes con el modelo real en una transacción que se deshizo, y en los cuatro casos el primero que se probó dejó de dudar las dos veces;
  - en las instalaciones siguientes el evaluador no volvió a dudar de lo enseñado: la fibra acomodada en las OT #31, #32 y #33, y la entrada de la fibra en las OT #32 y #33. Son pocas fotos y distintas entre sí: es lo que se midió, no una prueba de que fue la lección. La fachada lo muestra: dudó en la OT #31 y no en las dos siguientes, sin ninguna lección;
  - la imagen de catálogo que el usuario subió como «Medición de potencia» en las OT #27 a #32 salió «catálogo» las seis veces, también con lecciones ya guardadas;
  - el examen de esas cuatro lecciones casi no tuvo con qué comparar (una foto en la entrada de la fibra y en la fibra acomodada, ninguna en precinto y caja): todavía hay pocas fotos corregidas de cada tipo.

**NO VERIFICADO:**
- las lecciones de precinto y de caja cerrada en una instalación posterior, y las cuatro con fotos reales de técnicos: las de prueba se tomaron a una pantalla, con mucho acercamiento. La de caja cerrada acepta un acercamiento de la tapa aunque la plantilla pide la caja entera: lo decidió el usuario, avisado;
- **lo aprendido en local no viaja con el despliegue**: las lecciones son datos de la base local. Viajan en el paquete de §8.70, y así se cargaron en producción el 06/12/2026;
- una lección «tentadora» contra una de guardia con el modelo real (que el fondo blanco es normal): las dos que se probaron no cambiaron su propia foto, así que el examen no llegó a correr. Que una de guardia que deja de decir «catálogo» frena la lección está probado con el evaluador de mentira;
- dos personas guardando a la vez: el cerrojo (`select_for_update`) corrió en PostgreSQL con una sola;
- **en producción hay miradas que tardan más de 45 s** (medido en local: 52,6 y 55,8 s): `inspeccion_visual.analizar` las corta y la foto queda «no se pudo mirar» hasta el reintento. Es de antes de este cambio y no se tocó;
- la pantalla en producción: se desplegó el 06/12/2026 (`e24391a8`; la migración `0077_leccion_de_foto` se aplicó a las 10:52:59 de Bogotá y la web sirve la versión nueva), pero no había una instalación en «Por activar» con qué abrirla;
- cuánto bajan las dudas en producción (77 de 92): se mide después de enseñar con sus fotos reales.

---

### 8.70 DECISIÓN — El paquete de lecciones: lo aprendido en un Dexter se carga en otro sin repetir el entrenamiento (06/12/2026)

**El pedido.** El usuario, después de enseñarle cuatro lecciones al evaluador en su Dexter local: *«como podemos hacer para que el entrenamiento que se esta haciendo en local suba a produccion sin tener que repetir el proceso»*.

**Lo que pasaba, medido.** Las lecciones de §8.69 son datos de la base donde se enseñaron. El despliegue del 06/12/2026 llevó el código y la tabla llegó vacía: cuatro lecciones vigentes en local, cero en producción.

**La decisión.** Dos comandos, `exportar_lecciones_de_foto` e `importar_lecciones_de_foto` (`campo/paquete_de_lecciones.py`):

1. **Viaja la regla y nada más.** De qué foto de la plantilla es (código del tipo de trabajo y `requisito_id`), hacia dónde empuja y la frase. El paquete no lleva ningún identificador: ni la empresa, ni la foto con la que se enseñó, ni la orden, ni quién. La empresa de destino la elige quien importa, y la foto de la plantilla se busca allá por su nombre.
2. **Las puertas de una lección nueva, menos las que piden una foto.** El veredicto, la frase limpia y no corta, que no traiga un dato con forma de dato de un cliente, que la plantilla **vigente** del destino pida esa foto, que no sea un documento privado, y el tope por foto. Una rechazada no frena a las demás, y cada una dice por qué.
3. **Cargar dos veces no duplica.** La que ya está (la misma frase, vigente, para esa foto) se saltea, también si allá la enseñaron con otras palabras de encabezado.
4. **La que se quitó en el destino no vuelve por un paquete.** Quitar una lección es decir que dejaba pasar lo que no debía; el paquete siguiente, hecho donde sigue vigente, la reviviría sin que nadie lo decida. Si se la quiere otra vez, se enseña desde la pantalla, con su examen.
5. **Simula por defecto** y dice a qué base se conectó antes de escribir. No imprime la frase de ninguna lección.
6. **La pantalla dice que es importada.** Donde iría el nombre de quien la enseñó dice «importada, sin examen aquí». Se quita como cualquier otra.

**Lo que no garantiza, y se sabe.** **En el destino no hay examen.** El examen vuelve a mirar las fotos corregidas de esa base, y una base que recién recibe la función no tiene ninguna; además la foto con la que se enseñó no viajó. La lección llega con el resultado del examen de origen guardado aparte (`examen["importada"]`), no como si lo hubiera pasado allá. Tampoco se comprueba que la plantilla del destino pida lo mismo de esa foto que la del origen: se busca por nombre.

**Cómo se corrió contra producción.** Desde la PC del operador, con el comando dentro del contenedor local del backend (el mismo commit desplegado, más el comando) y la base de producción pasada por el entorno del proceso (`docker exec -e`, sin valores en la línea de comandos ni en la salida): primero el simulacro, después `--aplicar`. También se puede correr en la terminal del servidor, con el paquete por la entrada (`importar_lecciones_de_foto --org <empresa> -`).

**VERIFICADO:**
- backend, `test_paquete_de_lecciones`: 29 de 29 en PostgreSQL y en SQLite, y con las dos suites de §8.69, 103 de 103 en PostgreSQL:
  - el efecto: en la otra empresa, lo que viaja junto a una foto de ese tipo lleva la frase, y solo junto a esa foto;
  - el paquete no trae ningún identificador; salen solo las vigentes de esa empresa;
  - simular no escribe; dos veces no duplica; lo quitado allá no vuelve; el tope vale también dentro de un mismo paquete;
  - nueve motivos de rechazo, cada uno con su nombre, y la lección buena del mismo paquete se guarda igual;
  - manda la plantilla publicada más nueva del destino, no una vieja ni un borrador; el tipo de trabajo de otra empresa no sirve;
  - un paquete roto se dice (10 formas) y se lee con la marca que le pone la consola de Windows;
  - los comandos, con archivos de verdad: lo que sale de uno entra al otro, por archivo y por la entrada.
- **mutaciones:** 14, en dos tandas. Fallaron las 11 y las 5 pruebas que apuntaban a ellas y pasaron las demás; los archivos se restauraron byte a byte.
- **en producción (06/12/2026):** el simulacro dijo «se guardaría: 4» con 0 vigentes; con `--aplicar`, «guardada: 4» y 4 vigentes, todas de Rapilink y del tipo `traslado_servicio` (el de las instalaciones allá: 107 órdenes, y su plantilla vigente pide las cuatro fotos). Leído después en la base de producción: lo que viaja junto a la foto más nueva de cada uno de los cuatro tipos lleva su lección. Un segundo simulacro dijo «ya estaba: 4».

**NO VERIFICADO:**
- que el evaluador dude menos en producción con estas cuatro: se enseñaron con fotos tomadas a una pantalla, y no hubo una instalación nueva después de cargarlas;
- el rótulo «importada, sin examen aquí» en la pantalla de producción: el código que lo escribe todavía no se desplegó, así que hasta entonces esas lecciones se ven sin nombre al lado;
- el comando corrido en la terminal del servidor (se corrió desde la PC del operador).

### 8.71 DECISIÓN — La ONU se activa antes de enviar a validación: la app no deja enviar sin activarla, con una salida que le avisa a la oficina (06/12/2026)

**El pedido.** El usuario, mirando en «Por activar» una instalación con «La ONU no aparece activada desde la app: revísala en SmartOLT»: *«como se hace si el tecnico se le olvido activar la onu»*. Y después: *«construyelo»*.

**Lo que pasaba.** Nada se lo recordaba al técnico. La app dejaba enviar a validación sin tocar «Activar ONU», y la oficina se enteraba al revisar, con el técnico ya en otra casa: activarla a mano en SmartOLT o devolverle el trabajo.

**La decisión.**

1. **El servidor dice si esta orden la pide.** En el detalle de la orden (`tipo.pide_activar_onu` y `tipo.onu_activada`; `campo/onu_antes_de_enviar.py`): la pide si la empresa tiene encendido «Activar ONU» **y** la plantilla de esa orden tiene el botón en algún paso. No hay ninguna empresa en el código: sale de la configuración de cada una y de su plantilla. Si no se puede saber, contesta que no la pide; nunca tumba el detalle.
2. **La app no deja enviar sin activarla.** Es la última línea del mismo checklist que decide «Enviar a validación» (`CierreDeOrden`): primero se nombran los datos y las fotos que faltan, y cuando solo falta la ONU sale «Falta activar la ONU» con dos salidas: «Ir a activarla», que lleva al paso donde está el botón, y «No pude activarla».
3. **La salida: «No pude activarla», con su motivo.** No hay señal en el sitio, la ONU no aparece en la red, la activación dio error, u otro motivo (escrito, de al menos 5 letras). Con eso sí envía. El motivo viaja en los datos de la orden (`_onu_no_activada`) por la cola de siempre: se guarda sin señal y sube sola.
4. **La oficina lo lee antes de aprobar.** El punto de la ONU de «Lo que revisó Dexter» sigue en «revisar» —no pasa a «no cerrar»— y dice: «El técnico avisó que no pudo activar la ONU: *motivo*. Actívala en SmartOLT antes de aprobar, o devuélvele el trabajo.» También sale en el formulario del trabajo, con sus palabras y no con la clave. Si la ONU quedó activada o la activación está en curso, manda eso y no el aviso.
5. **La que ya estaba activada no es un «no pude».** Buscar la ONU solo lee: si la búsqueda la encuentra ya autorizada no hay nada que activar y no queda ningún pedido en el servidor, así que la app exigiría algo que no se puede hacer. La app lo avisa sola, con el serial, y la oficina lee: «El técnico avisó que la ONU ya estaba activada en la red (serial …): revisa en SmartOLT que sea la de este cliente antes de aprobar.»

**Lo que el servidor NO hace, a propósito.**

- **No rechaza un envío a validación sin ONU.** Los teléfonos con una versión anterior no conocen el aviso: un rechazo los dejaría con el trabajo trabado. El freno es de la app; el servidor le sigue avisando a la oficina, como antes.
- **No rechaza un aviso mal formado: lo limpia.** El teléfono manda juntas todas las respuestas pendientes de una orden, y un rechazo las deja todas sin subir (`sync_queue_service._procesarDatosDirty`). Un motivo que no conoce queda como «otro», y el detalle se acota a 200 letras, sin saltos de línea.
- **No compara el aviso contra la revisión vieja.** Lo guardado está limpio y puede no ser igual a lo que el teléfono reenvía: chocaría para siempre.
- **El aviso no va al modelo.** Es texto libre del técnico para la oficina; el cotejo del reporte con el ticket lo excluye por su nombre.

**La app solo ofrece la salida donde el servidor pidió la ONU.** Una clave que no es de la plantilla el servidor la rechaza, y un servidor que todavía no conoce el aviso rechazaría la app nueva. Como el aviso solo se ofrece y se manda cuando el servidor contestó que la pide —y uno viejo nunca lo contesta—, la app nueva puede llegar antes que el servidor sin trabar a nadie.

**Lo que no se exige.** Una orden bajada antes de la versión 34 de la base del teléfono, hasta que se vuelve a leer (frenar por un dato que el teléfono todavía no tiene sería peor que no recordarlo una vez); un botón con «mostrar solo si…» que no se cumple; y el cierre después de aprobada, donde la oficina ya decidió.

**Medido antes de construir.**

- **Producción (solo lectura, 06/12/2026):** Rapilink tiene encendidos «Activar ONU» y «validar antes de activar». La plantilla vigente de las instalaciones (`traslado_servicio`, versión 10, 4 pasos) tiene el botón en el paso 3, «Instalación», sin condición; «Enviar a validación» sale en el último. Hay 89 órdenes abiertas de ese tipo. Con el código nuevo leyendo esa base, la regla contesta «la pide, sin activar», y ninguna orden lleva la clave del aviso.
- **Local (dentro de una transacción que se deshizo):** el detalle de dos órdenes de instalación contestó `pide_activar_onu: true`, `onu_activada: false`; mandar el aviso por el camino del teléfono contestó 200, y el punto de la ONU de la oficina salió con el texto nuevo.

**VERIFICADO:**

- backend, `test_onu_antes_de_enviar`: 37 de 37 en SQLite; en PostgreSQL, junto con los otros 45 archivos de prueba que tocan lo que cambió (el detalle de la orden, el guardado de los datos, la revisión del cierre, el formulario del trabajo y el cotejo), 694 de 694. No hace falta ninguna migración:
  - el detalle, por su ruta real: la pide y dice si quedó activada; con la empresa apagada, sin el botón en la plantilla o sin configuración, no la pide; si falla leerlo, no tumba el detalle ni la da por activada; la configuración se lee una vez por orden;
  - el aviso, por la ruta de los datos: llega junto con las demás respuestas y se guarda limpio; siete formas mal hechas, ninguna rechazada; se puede quitar; ninguna otra clave fuera de la plantilla pasa; reenviarlo con la revisión vieja no choca;
  - la oficina: sin aviso dice lo de siempre; con aviso, el motivo y qué hacer; activada o activándose, el aviso no se dice; la que ya estaba se dice distinto; en el formulario sale con sus palabras; y no va entre lo que se le manda al modelo, tampoco si estuviera guardado como un texto suelto.
- app, la batería completa: 1.736 pasaron y 1 se omitió (ya se omitía), y `dart analyze` no encontró nada nuevo:
  - la regla y el checklist, sin Flutter; la pantalla de ejecución (16 pruebas: frena y ofrece las dos salidas, «Ir a activarla» cambia de paso, «No pude activarla» guarda y sigue al resumen de envío, «Otro motivo» exige escribir, lo activado según el servidor o visto en la pantalla no frena, la búsqueda que la encuentra activada avisa sola, otro dato que falta se nombra primero, y donde no se exige no se ofrece ni se avisa);
  - el detalle del servidor → la base del teléfono → la regla, y el aviso de ida hasta la cola de envío;
  - la base del teléfono: una nueva trae las dos columnas, y una de la versión 33 con órdenes se actualiza sin perderlas.
- **mutaciones:** en el servidor, 21 en cinco tandas: tres de conjunto y dos para repetir solas las siete que en su tanda quedaban tapadas por otra (o no estaban, como la del cotejo); cada una hizo fallar la prueba que le apuntaba. En la app, 17 en tres tandas —fueron por tanda, no de a una— y 2 repetidas solas; en cada tanda fallaron las pruebas de lo que se había roto. Los archivos se restauraron byte a byte las dos veces.
- la app 1.0.48: compilada contra el servidor de producción y firmada con la clave de siempre (comprobado con `apksigner`); adentro lleva la versión 1.0.48 (48), la dirección de producción y el texto de la pantalla nueva.

**NO VERIFICADO:**

- **nada se probó en un teléfono.** La pantalla se probó con las pruebas de Flutter, no con un aparato en la mano;
- una activación de verdad: en local los efectos externos están apagados y la ONU nunca queda activada, así que «activada» se probó con el servidor de las pruebas. Por lo mismo, toda instalación de prueba en local con la app 1.0.48 va a necesitar «No pude activarla»;
- la actualización de la base en un teléfono con órdenes reales (se probó con una base de la versión 33 fabricada);
- cuántas veces la oficina recibe un «no pude»: se va a saber cuando la app esté en la calle. Si el aviso se vuelve la forma normal de enviar, el freno no está sirviendo y hay que mirarlo.

### 8.72 DECISIÓN — Un contrato cuyo servicio se borró en el proveedor se anula y la orden vuelve al técnico; el contrato del proveedor se puede reiniciar al tope (11/12/2026)

**El pedido.** Caso real: la OT-576 creó el servicio 8096 y alguien lo borró a mano en WispHub. El contrato quedó trabado:
- el costo y el serial no se podían escribir;
- el contrato del proveedor llegó a «se pidió demasiadas veces»;
- `anular` rechaza, a propósito, un contrato que ya está en el proveedor.

El usuario pidió poder «mandar para atrás» y reiniciar desde la plataforma. Eligió dos botones, solo para gestión: **«Anular y devolver al técnico»** y **«Reiniciar los intentos»**.

**La ficha:**
- diseño: `SPEC/objetivos/anular-contrato-borrado-en-el-proveedor.md`;
- plan: `SPEC/objetivos/anular-contrato-borrado-en-el-proveedor.plan.md`.

**Cómo funciona «Anular y devolver al técnico»:**
- **El motor comprueba primero en el proveedor, solo leyendo** (`alta_de_cliente.sigue_en_el_proveedor`, ruta `/interno/contrato/<id>/sigue-en-el-proveedor`).
  - Busca el número de servicio por la IP del contrato en clientes e instalaciones, y por la cédula en las listas que declaran ese filtro.
  - Devuelve `existe`, `no_existe` o `no_se_pudo_comprobar`, sin filas del proveedor.
  - Lo que no pudo revisar por cédula lo dice en sus avisos. En Rapilink, la lista de instalaciones no declara ese filtro.
- **Solo `no_existe` anula.** Con `existe` (puede ser otro registro: el proveedor reusa los números), con `no_se_pudo_comprobar` o con algo en vuelo, no se toca nada. Cuenta como «en vuelo»: el alta, la activación, el contrato del proveedor, el costo y el serial, y las fotos.
- **Gestión confirma que miró en el proveedor.** Tiene que marcar «Revisé en el proveedor», que viaja como un `true` de verdad.
  - **Por qué:** lo pidió la auditoría de frontera. La comprobación automática no ve una instalación a la que le cambiaron la IP, y anularla con el servicio vivo deja dos clientes.
- **La anulación lleva su condición en la misma sentencia:** mismo estado, mismo número de servicio y nada en vuelo.
- **Después, `devolver_por_contrato_anulado`:**
  - Relee la orden bloqueada.
  - Pasa la validación de `aprobado` a `requiere_correccion`. `aprobado` deja de ser terminal **solo por este camino**.
  - Pasa la orden a `correccion_requerida` y sube la vuelta.
  - Deja el evento `contrato_anulado_borrado_en_el_proveedor`, con el contrato, el número viejo, el motivo y quién.
  - Borra la respuesta de las verificaciones `se_marca_con: contrato` y le avisa al técnico.
- **Solo con la orden terminada o ya devuelta.** Con la orden en curso no se ofrece ni se pregunta al proveedor.
- **Al finalizar se exige un contrato nuevo vigente** (`falta_contrato_nuevo`, en `CompletarTrabajoView`). La prueba mostró que, sin esa guarda, la casilla vieja del borrador del teléfono dejaba finalizar sin contrato.
- **La ONU no se toca.** La pantalla avisa que queda autorizada en la OLT con el nombre anterior.

**Cómo funciona «Reiniciar los intentos»:**
- Solo al tope y sin un pedido en vuelo.
- **No vuelve el contador a 0**, porque repetiría la clave idempotente del primer pedido. Abre una **ronda**: el motor arma `contrato_del_proveedor:<id>:r<ronda>:<intento>`, con un tope de 10 rondas. La ronda viaja solo desde la segunda, así un motor viejo no rechaza el pedido durante un despliegue.
- Queda escrito quién lo pidió. Si el pedido no sale, se dice.

**VERIFICADO:**
- motor: `test_alta_de_cliente` (sección 27), `test_alta_ruta` (sección 10), `test_contrato_del_proveedor` (la ronda) y `test_nucleo_sin_tenants`, todos en verde;
- backend contra PostgreSQL: `test_anular_y_devolver`, 26 casos. Con las suites vecinas (alta, contrato, contrato del proveedor, devoluciones, cierre, transiciones), 296 al cerrar el bloque y 191 después de los arreglos, sin rojos. `makemigrations --check`: al día, con la 0078 nueva;
- web, vitest de «Por activar»: 30 de 30;
- **revisión de PII:** sin hallazgos confirmados;
- **auditoría de frontera:** sin críticos. Sus dos importantes (la IP cambiada y la orden sin bloquear) y dos menores quedaron arreglados, cada uno con su prueba vista fallar primero.

**NO VERIFICADO / PENDIENTE:**
- **El filtro `/api/instalaciones/?id_servicio=` no se midió.** Tampoco se midió buscar por cédula en instalaciones: el disco lleno impidió la lectura en vivo, y la clave del proveedor no está en esta máquina. Si se mide y sirve, se declara en la config y el aviso deja de salir.
- **La app sigue mostrando la casilla del contrato marcada por la vuelta anterior.** Es solo lo que se ve: el servidor ya no deja finalizar sin contrato nuevo. El cambio de la app espera a reconstruir la imagen de Flutter, borrada en la limpieza de Docker del 11/12/2026.
- **Menores anotados:**
  - la firma del cliente en el proveedor no cuenta como «en vuelo»;
  - la ruta interna no usa el id del contrato, como las demás rutas internas;
  - el motivo es texto libre y va a la bitácora y al aviso, igual que en la devolución de siempre. Se podría pasar por el redactor.

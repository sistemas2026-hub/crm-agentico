# Estructura del proyecto

> Entregable 3 de 9. Agosto 2026.

## La única regla

El proyecto se parte en dos zonas, y toda la arquitectura depende de que no se mezclen:

| Zona | Qué es | Puede conocer un cliente |
|---|---|---|
| `nucleo/` | El motor | **Nunca** |
| `tenants/` | Configuración por empresa | Es su razón de existir |

Dar de alta un ISP nuevo es: fila en `tenants` (tabla), archivo en `tenants/` (carpeta), cargar sus documentos. **Cero cambios en `nucleo/`.**

Si al escribir código en el núcleo aparece la necesidad de distinguir un cliente, no se resuelve con un `if`: significa que **falta un campo en la configuración**.

### Un matiz sobre esa regla: dato de tenant no siempre es secreto

`auth_ref` (nombre de un secreto, valor cifrado en `asistente.tenant_secrets`) resuelve el caso de las credenciales. Pero hay datos que **varían por empresa sin ser secretos** — un subdominio, un ID de cuenta externa. Ahí no corresponde ni un literal fijo en el YAML (viola la regla: sería un dato de una empresa mezclado con el motor si `nucleo/` lo asumiera fijo) ni cifrarlo sin necesidad.

Solución (agosto 2026, ver CLAUDE.md "Esto es SaaS multi-tenant"): `TenantConfig.variables_tenant` (texto plano, editable desde la interfaz, persistido por tenant en `asistente.tenant_config`) + `Herramienta.base_url_ref` (el NOMBRE de la variable, mismo patrón que `auth_ref`). Primer y único uso hoy: el subdominio de SmartOLT (`SMARTOLT_SUBDOMINIO`, ver PRD §7.7) — el próximo ISP que se conecte carga el suyo desde `/settings/canales/smartolt`, sin tocar ningún YAML.

### Y no depende de que alguien se acuerde

```
py -3.13 tests/test_nucleo_sin_tenants.py
```

Lee los slugs de `tenants/*.yaml` y falla si alguno aparece bajo `nucleo/`. También caza las formas de colar lógica por cliente sin nombrarlo: ramas por tenant, comparaciones contra slug literal, URLs de servicios concretos embebidas.

Ignora comentarios y docstrings —documentar por qué existe una regla no es violarla— pero **no** las cadenas dentro del código, que es justamente donde se escondería un slug.

Cuando falla, no se agrega una excepción. Se mueve el comportamiento a la configuración.

## Mapa

```
nucleo/                    EL MOTOR — genérico, sin clientes
  config/                  carga y validación de tenant.config.yaml
  seguridad/               listas blancas, frontera de autorización, techo,
                            interruptor, aprobación, idempotencia, redacción,
                            guardia de salida, verificación de identidad
  herramientas/            tipos genéricos: http · agregado · sql · batch · interno ·
                            web (el panel del proveedor cuando su API no alcanza)
  ingesta/                 fragmentación, contextualización, versionado
  recuperacion/            búsqueda híbrida, ensamblado del prompt
  modelo/                  cliente LLM, selección por canal/rol, bucle de tool calling
  canales/                 whatsapp, web; los turnos en vuelo (un despliegue
                            los espera antes de salir: en_vuelo, gunicorn_conf)
  persistencia/            repositorios sobre Supabase
  observabilidad/          auditoría, consumo, registro sin PII
  relevo/                  el traspaso IA ↔ humano: control, transiciones,
                            efectos externos, reconciliador
  seguimiento/             escalamiento, agendamiento, importación de tickets,
                            verificación de acción
  habilidades/             procedimientos que se cargan cuando hacen falta
  programador/             el reloj de tareas y su cola persistente
  conectores/ facturacion/ ingesta/  (ver el árbol real)
  reloj.py                 el daemon de tareas periódicas; las empresas que
                            atiende salen de asistente.tenant_config

tenants/                   DATOS por empresa — sin código
  tenant.config.example.yaml    plantilla de alta
  rapilink.config.yaml          primer despliegue

supabase/                  migraciones SQL
cli/                       utilidades operativas
evaluacion/                sets dorados por tenant (<slug>.casos.yaml)
tests/                     incluye la guarda del núcleo

django-crm/                LA PLATAFORMA — CRM (BottleCRM/Django-CRM)
  backend/                 Django + DRF. Las apps vendorizadas (common, accounts,
                            cases, contacts, leads, opportunity, tasks, invoices,
                            orders, business_hours, macros) se dejaron como venían.
                            Las tres NUESTRAS están marcadas como tales en
                            crm/settings.py::INSTALLED_APPS:
    campo/                 OPERACIÓN DE CAMPO Y CUADRILLAS — 414 archivos y 74
                            migraciones: casi el triple que todo nucleo/, que son
                            145. La orden de trabajo, el día publicado,
                            el reparto, el cierre y su revisión, el contrato de
                            servicio, el inventario, el dinero y las fotos
      services/            lo que no es vista ni modelo (30): despacho · validador
                            · coincidencia · catálogo · idempotencia · transiciones
                            · alta y cierre en el ISP · inventario · mediciones ·
                            marca de agua · storage · push_fcm · telemetría
      tests/               199 archivos — es donde se mide este módulo
      migrations/ management/ templates/
    operaciones/           M02 actividades · M03 programación · M09 Supervisor NOC
                            IA — 211 archivos, 29 migraciones. Comparte Org,
                            Profile, Case y OrdenTrabajo con campo/, no los duplica
    solicitudes/           el formulario de contratación — 28 archivos
  frontend/                SvelteKit — 36 carpetas bajo routes/(app)/. Quince le
                            hablan a nucleo/canales/api.py (/agentes, /asistente,
                            /simulador-whatsapp, /centro-mando, /conversaciones,
                            /clientes, /conectores, /consumo, /habilidades,
                            /manual, /tickets, /configuracion-guiada, /documents,
                            /settings, /team); las demás, al backend de Django
```

*Este mapa listaba **9** submódulos y los reales son **15** (medido el
24/09/2026 con `ls -d nucleo/*/`). Faltaban `relevo/`, `seguimiento/`,
`habilidades/`, `programador/`, `conectores/` y `facturacion/` — seis piezas
que crecieron sin que el mapa las siguiera. `SPEC/CONTEXTO_PROYECTO.md` decía
11, también viejo. Si volvés a encontrar una diferencia, el árbol manda.*

*Y volvió a pasar, más grande: hasta el **02/12/2026** este mapa resumía todo
`django-crm/backend/` en «Django + DRF» y el frontend en tres rutas. Lo real son
**tres apps propias** —`campo/` (414 archivos, 74 migraciones), `operaciones/`
(211, 29) y `solicitudes/` (28, 6)— y **36** carpetas de ruta, de las que **15**
hablan con el motor. Solo `campo/` tiene casi el triple de archivos que todo
`nucleo/` (145), que es lo único que este mapa detallaba en serio.
Es decir: el módulo donde vive la operación de campo
—órdenes, contrato, cierre, inspección visual de fotos— no estaba en el mapa, y
una sesión que leyera solo este archivo antes de construir no lo encontraría.
Pasó: el 02/12 se escribió una comparación de la cédula del contrato que el PRD
§8.35 ya resolvía desde el 13/11, y se descartó el commit. Medido con
`git ls-tree -r --name-only origin/fix/integracion-wisphub -- django-crm/backend/<app>/`
y `git grep -l -E 'PRIVATE_ASISTENTE|motor:5000|/api/asistente'` sobre las rutas.*

**`tenants/` no contiene código a propósito.** El validador vive en `nucleo/config/schema.py`: la configuración es dato, y lo que la interpreta es motor.

### `django-crm/`

Es el proyecto [Django-CRM/Django-CRM](https://github.com/Django-CRM/Django-CRM) (BottleCRM), **vendorizado sin su historial de git** — se copió el estado del código, no se clonó ni se agregó como submódulo. Motivo: unificar todo en un solo repo (`sistemas2026-hub/crm-agentico`) para que cloná-y-arrancá alcance con un solo `docker compose up`, sin manejar dos remotos.

Costo de esa decisión: **actualizar del proyecto original a futuro es manual** (no hay `git pull` que traiga cambios de upstream — hay que copiar lo que corresponda a mano). A cambio, no se carga el historial de miles de commits ajenos dentro de este repo.

Sigue siendo, en espíritu, la misma separación núcleo/tenant: `django-crm/` es la plataforma (genérica, de terceros), y lo que le agregamos encima para hablarle al motor (`frontend/src/routes/(app)/agentes/`, `/asistente/`, `/simulador-whatsapp/`, y sus proxies en `frontend/src/routes/api/`) es la integración específica de este producto — no se tocó el resto del CRM.

`docker-compose.yml` (en la raíz) levanta todo junto: `db`, `redis`, `backend`, `celery-worker`, `celery-beat`, `frontend` (de `django-crm/`) y `motor` (`nucleo/`), en la misma red — el frontend le habla al motor por `http://motor:5000`, igual que le habla a Postgres por `db:5432`.

Los embeddings del corpus (`nucleo/recuperacion/embeddings.py`) van a la API de OpenAI (`text-embedding-3-large`), no a un modelo local: hasta agosto 2026 corría un contenedor `ollama` aparte con `bge-m3` (~2-3 GB de RAM) solo para esto, pero el VPS no tenía recursos de sobra para sostenerlo junto con todo lo demás, y era su único consumidor — los cinco roles de chat ya estaban redirigidos a `deepseek-v4-flash`. Tampoco se puede resolver con DeepSeek — su API expone `/models` y `/chat/completions`, pero `/embeddings` devuelve 404 (verificado); un modelo de chat no produce vectores. El motor requiere `OPENAI_API_KEY` en el entorno.

## Dónde aterriza lo que ya existía

El sistema actual se **absorbe**, no se rescribe. Casi todo era ya configuración disfrazada de código:

| Hoy | Destino | Naturaleza |
|---|---|---|
| `AGREGACIONES` (filtros verificados) | `tenants/rapilink.config.yaml` | ✅ ya portado |
| Listas blancas por área | `roles.*.campos_permitidos` | ✅ ya portado |
| `AREAS` (4 roles) | `roles` | ✅ ya portado |
| Motor de agregación | `nucleo/herramientas/agregado.py` | Código genérico |
| `filtrar_campos()` | `nucleo/seguridad/listas_blancas.py` | Código genérico |
| `registrar_auditoria()` | `nucleo/observabilidad/auditoria.py` | Código genérico |
| `construir_system()` | `nucleo/recuperacion/prompt.py` | Código genérico |
| `cli/banco_pruebas.py` | semilla de `evaluacion/` | Casos → tabla |
| `cli/informe_materiales.py` | herramienta tipo `batch` | Ya declarada en config |

`soporte_wisphub.py` sigue funcionando mientras tanto. La migración es incremental: cada pieza que se mueve al núcleo se valida contra el banco de pruebas antes de retirar la anterior.

## Variables de entorno

Ninguna vive en los YAML. La configuración solo guarda **nombres** (`auth_ref: WISPHUB_API_KEY`); el validador rechaza el archivo si detecta un valor con pinta de credencial.

**Retiradas del `.env` (18/08/2026): `VITE_SUPABASE_URL` y `VITE_SUPABASE_ANON_KEY`.** Esta tabla las listaba como si el frontend hablara directo con Supabase (cliente en el browser, protegido por RLS con la clave anónima) — un diseño que quedó atrás: la app web habla con Django (JWT vía BottleCRM, ver `hooks.server.js`), nunca con un cliente Supabase del lado del navegador. Grep sobre todo el repo (`nucleo/`, `django-crm/backend/`, `django-crm/frontend/`) no encontró ni una referencia a ninguna de las dos — probable residuo de `isp-reports-app`, que sí usa ese patrón.

```
WISPHUB_API_KEY            clave del ISP
WISPHUB_BASE_URL
WISPHUB_MODO_REAL

SMARTOLT_API_KEY           clave del ISP (header X-Token, ver PRD §7.7)
SMARTOLT_BASE_URL          seed local -- una vez cargado el tenant, el
                            subdominio real vive en variables_tenant (DB),
                            no en el .env (ver el porqué mas abajo)

SUPABASE_SERVICE_ROLE_KEY  ⚠️  solo migraciones (ver abajo)

DATABASE_URL               conexión al Postgres del Supabase propio
POSTGRES_PASSWORD          la usa DATABASE_URL; separada para poder rearmarla
POOLER_TENANT_ID           lo exige Supavisor en el usuario: postgres.<id>

REGISTRO_CLAVE_HMAC        opcional: clave del HMAC con que el log nombra a una
                            persona sin escribir su telefono
                            (nucleo/observabilidad/registro.py). Sin ella se
                            deriva de SECRETOS_CLAVE_MAESTRA
```

### El log del motor no lleva datos de clientes

Todo lo que el camino de un turno escribe en su log pasa por
`nucleo/observabilidad/registro.py::registrar(componente, evento, **campos)`:
evento de texto fijo, lo variable en campos que se redactan si tienen forma de
telefono, wamid o texto libre, y las excepciones por tipo, sqlstate y
`archivo:linea` -- nunca `str(e)`, que es donde viaja el valor que fallo. Para
seguir un caso se usan ids internos (`conversation_id`, `mensaje`); a una
persona se la nombra con `ref_sesion()` (HMAC con una clave derivada por HKDF,
contexto `dexter/log-ref/v1`; no hash plano: un telefono se enumera). Las
referencias sirven solo para buscar en el log: nunca como clave, identidad ni
permiso. Un error HTTP (404, 409, un `abort()`) conserva su codigo y sale como
JSON generico; solo lo no atrapado es un 500. `tests/test_registro_sin_pii.py` prohibe `print` en esos modulos e
inyecta valores canario por cada camino de WhatsApp. Motivo y medicion: D20.

`django-crm/.env.docker.local` (ignorado por git) apunta Django al mismo Postgres, sobreescribiendo el bloque de base de datos de `.env.docker`. El servicio `db` del compose sigue existiendo pero ya no se usa.

### ⚠️ `BYPASSRLS` no es solo de `SUPABASE_SERVICE_ROLE_KEY`

Ese rol tiene `BYPASSRLS`: **las políticas de aislamiento no se evalúan para él**. Comprobado en la prueba del esquema — como superusuario se ven los datos de todos los tenants.

**Y el rol `postgres` de esta instalación también lo tiene.** Verificado contra la base: `select rolbypassrls from pg_roles where rolname='postgres'` devuelve `true`. Como `DATABASE_URL` conecta justamente como `postgres`, cualquier consulta que se quede en ese rol ve los datos de todas las organizaciones sin que nada lo impida.

Por eso `DATABASE_URL` tiene **dos usos que no hay que confundir**:

| Uso | Rol efectivo | Quién |
|---|---|---|
| Operación: migraciones, carga de configuración y corpus | `postgres` | `cli/`, `supabase/202608042055_schema.sql` |
| Servir peticiones | `app_backend` | `nucleo/persistencia/db.py` |

El motor abre transacción, hace `set local role app_backend` y fija `set local app.current_tenant` en cada operación — ver el encabezado de `nucleo/persistencia/db.py`. Ambos `local`, para que una petición no herede el tenant de otra al reutilizarse la conexión.

Medido sobre `asistente.conversations` con una fila cargada:

| Conexión | Filas visibles |
|---|---|
| `postgres` (BYPASSRLS), sin fijar tenant | 1 |
| `app_backend` + tenant correcto | 1 |
| `app_backend` + tenant de otra empresa | 0 |
| `app_backend` **sin** fijar tenant | 0 |

La última fila es la propiedad que importa: olvidar fijar el tenant no devuelve todo, devuelve nada. Falla cerrado.

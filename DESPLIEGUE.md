# Despliegue

> Agosto 2026. Complementa [ARQUITECTURA.md](ARQUITECTURA.md), que explica **cómo se organiza** el código; esto es **cómo se pone a andar** y qué falla por el camino.

## Dónde vive cada cosa

Un solo VPS (`86.48.18.185`) gestionado con **Dokploy**, con varios proyectos que no se conocen entre sí:

| Stack | Qué es | Lo usa |
|---|---|---|
| `supabase-515b-*` | Supabase viejo, Postgres 15 | El proyecto **isp-reports**. No es nuestro; no se toca |
| `automatizacion-rp-supabase-dgimpk-*` | Supabase nuevo, Postgres 17 | **Este** proyecto: CRM y asistente |
| `crm-agentico-*` | La plataforma (este repo) | — |

De Supabase esta plataforma usa **solo Postgres**. Ni Kong, ni GoTrue, ni Storage, ni Realtime: el CRM tiene su propia autenticación en Django y el motor habla a la base con psycopg. Si algún día pesa la complejidad operativa, esa es la pregunta a hacerse.

Que no se usen **no quiere decir que estén apagados**: la plantilla de Supabase los publica igual, y el 15/09/2026 PostgREST estaba exponiendo la base del CRM por HTTP. Ver §4.b.1 antes de tocar el proyecto Supabase en Dokploy.

## Desarrollo local contra la base real

Para probar un cambio sin pasar por Dokploy: `docker compose up` (el compose de **desarrollo**, no el de producción) ya puede apuntar el CRM y el motor al Supabase real del VPS en vez de al Postgres local del propio compose. No hace falta tocar código ni el compose — la traducción ya está armada, ver el comentario en el servicio `backend` de `docker-compose.yml`. Lo único que decide a cuál base se conecta es **el `.env` de la raíz**.

```
DBHOST=crm.rapilinksas.co
DBPORT=5433
DBNAME=postgres
DBUSER=postgres.<tenant-id-del-pooler>
DBPASSWORD=
```

Con esas cinco variables presentes en `.env`, `backend`, `celery-worker`, `celery-beat` y `motor` se conectan al Supabase real — Compose interpola `${DBHOST:-db}` desde ese archivo antes de levantar los contenedores. El servicio `db` del compose se sigue levantando (nadie lo quitó del `depends_on`) pero queda sin usar; es ruido, no un problema. Para volver a la base local, basta con comentar o borrar esas cinco líneas del `.env` — sin `DBHOST` en el entorno, el default `db` de cada servicio vuelve a mandar.

**Esto no es una copia. Es la base de producción**, la misma que atiende `agent-api.rapilinksas.co`. Antes de usarlo:

- **Las migraciones corren solas al arrancar** (`entrypoint.sh`, `python manage.py migrate --noinput`). Un cambio de esquema que no esté listo para producción no se prueba así — se aplica ahí mismo, en caliente, contra la base real. Tanto el motor como el backend imprimen un aviso cuando `DBHOST` no es local, para que esto no pase desapercibido.
- **`WISPHUB_MODO_REAL=true` en el `.env` de la raíz** significa que el motor llama a la API real de WispHub, no a datos simulados. Una herramienta de lectura no hace daño; `registrar_pago` sigue exigiendo confirmación humana, pero esa confirmación pasa a ser sobre un pago de verdad.
- **Dos personas trabajando así a la vez chocan.** Dos entornos locales corriendo migraciones o escribiendo conversaciones contra la misma base al mismo tiempo compiten por las mismas filas — ver la nota sobre colaboración en la rama compartida. Avisar antes de usarlo, no asumir que nadie más está.
- El backend se conecta como `postgres`, que tiene `BYPASSRLS` (ver ARQUITECTURA.md). Local o en el VPS, la separación por tenant no lo protege: ve todo.

**Embeddings del corpus: API de OpenAI, no Ollama** (agosto 2026 -- ver `nucleo/recuperacion/embeddings.py`). El VPS no tenia recursos de sobra para correr un modelo local ademas de todo lo demas (el CRM, el motor, dos Supabase, Traefik), y el unico consumidor de ese contenedor era la vectorizacion del corpus: los cinco roles de chat ya estaban redirigidos a DeepSeek/Anthropic, asi que no hacia falta para nada mas. Se saco el servicio `ollama` de los dos compose (dev y prod) en vez de dejarlo corriendo sin uso.

Requiere `OPENAI_API_KEY` en el `.env` (dev) o en las variables de Dokploy del servicio `motor` (prod) -- ver la tabla de variables mas abajo. `cli/banco_pruebas.py` y `cli/prueba_velocidad.py` (PRD.md 7.1.1, comparar modelos de chat) siguen hablando contra el Ollama nativo de tu maquina si lo tenes instalado; eso no cambio, es un uso aparte del RAG.

**Recargar el corpus de produccion ya no necesita tunel SSH.** Antes habia que vectorizar desde una maquina de desarrollo apuntando al Ollama del servidor por un tunel, porque Ollama no publica puerto al host. Con OpenAI de por medio no hay ningun servicio de red al que hacerle tunel -- el script corre igual desde donde esten los `.docx` (`corpus/<slug>/*.docx`, que estan en `.gitignore` y nunca llegan a la imagen del motor), apuntando el `.env` local a la base real:

```
py -3.13 cli/cargar_corpus.py rapilink --forzar
```

Hecho en vivo el 13/08/2026: 106 fragmentos recargados con el `bge-m3` del servidor en 49 segundos -- pero ese fue el ultimo tunel: mas tarde ese mismo dia se paso a embeddings de OpenAI, asi que esos 106 quedaron obsoletos otra vez y hay que recargarlos una vez mas (ya sin tunel) antes de que el RAG vuelva a servir contexto real.

**No hay recarga en caliente del frontend dentro de Docker.** El código entra por un bind mount desde Windows y los eventos de archivo del host no cruzan al contenedor Linux, así que Vite nunca se entera de un cambio: sigue sirviendo el módulo compilado viejo. No falla ni avisa — se edita, se recarga el navegador y no pasa nada; o peor, SSR y cliente quedan en versiones distintas y sale `hydration_mismatch` en consola. Después de editar cualquier archivo del frontend:

```
docker compose restart frontend
```

El sondeo de archivos (`usePolling`), que es el arreglo habitual, **se probó acá y empeora las cosas**: deja el proceso a ~25% de CPU constante y le come el turno al servidor hasta que deja de responder (medido: `/login` cuatro minutos sin devolver un byte; apagándolo, 200 y CPU a 0%). Está detrás de `VITE_USE_POLLING`, apagada.

Y paciencia con el arranque en frío: la primera petición a cada ruta compila a través del bind mount y puede tardar un minuto. Después queda cacheada y responde en milisegundos.

⚠️ **No correr `pnpm build` ni `pnpm check` en Windows con el contenedor levantado.** Los dos ejecutan `svelte-kit sync`, que reescribe `.svelte-kit/generated/` — una carpeta que vive en el bind mount, o sea compartida con el contenedor. pnpm trunca los nombres de directorio largos en Windows, así que las rutas quedan escritas cortas y el contenedor (Linux, rutas completas) deja de resolverlas: la aplicación entera pasa a devolver **500** con `Failed to resolve import ... Does the file exist?`. El síntoma no apunta para nada a la causa. Si ya pasó:

```
docker exec <contenedor-frontend> sh -c "cd /app && pnpm exec svelte-kit sync"
docker compose restart frontend
```

Para verificar tipos o compilar sin romper el entorno, hacerlo **dentro** del contenedor: `docker exec <contenedor-frontend> pnpm check`.

## Un entorno local de verdad, sin tocar produccion

Armado el 24/09/2026. Hasta ese dia "local" significaba *codigo local contra la
base de produccion*: el `.env` de la raiz tiene `DBHOST=crm.rapilinksas.co` y es
lo unico que decide a que base se conecta todo el stack, motor incluido. Eso no
es aislamiento -- el motor **escribe** su auditoria (`tool_calls`, conversaciones,
consumo) ahi.

La receta, verificada de punta a punta:

```
# 1. La base del motor, desde cero y por el ledger
DBPASSWORD=<la del postgres local>  IMAGEN_DJANGO=<imagen del backend>    py -3.13 cli/base_desde_cero.py --base dexter_local       --host localhost --puerto 5432 --usuario postgres

# 2. La organizacion la crea django-crm, no el asistente
manage.py shell -c "from common.models import Org; Org.objects.get_or_create(name='...')"

# 3. La config del tenant
DBNAME=dexter_local ... py -3.13 cli/cargar_config.py tenants/rapilink.config.yaml --forzar
```

**Tres cosas que no son evidentes:**

- `cargar_config.py` toma la **ruta del YAML**, no el slug. Con el slug falla con
  un `FileNotFoundError` que no explica nada.
- El paso 2 no se puede saltear: *"el asistente no inventa organizaciones, esa
  tabla la mantiene django-crm"*. Sin una fila ahi, el paso 3 se niega.
- El `--forzar` del paso 3 **no es a ciegas**, y conviene saber por que. La
  guarda de alineacion git bloquea cuando la copia local difiere de origin, para
  evitar cargar a produccion desde un repo desincronizado. Pero **no distingue
  una base local recien creada de la real**: aca la base tenia diez minutos y
  salio de esa misma copia de trabajo. La guarda no tiene forma de saberlo, asi
  que el escape es legitimo con el motivo escrito. Si algun dia se afina, esa es
  la distincion que le falta.

La config nace con la **autonomia DETENIDA** hasta que alguien la habilite: falla
cerrado, tambien en local.

## Preproducción: la puerta antes de subir (25/11/2026)

Un push a `fix/integracion-wisphub` **es** un despliegue (§2), así que lo que no se probó antes de ese push se prueba con los clientes. La receta de arriba armaba una base local a mano; esto la convierte en un comando y le agrega lo que faltaba: el código **compilado y arrancado como en producción**.

```bash
bash scripts/preproduccion.sh arriba       # la primera vez, ~10 min: todo desde cero
bash scripts/preproduccion.sh actualizar   # tu cambio, sobre la base que ya tiene datos
bash scripts/preproduccion.sh estado       # dónde entrar y con qué cuentas
bash scripts/preproduccion.sh abajo        # borra todo, base incluida
```

Se entra en `http://localhost:3300` con las cuentas de `.preproduccion/cuentas.json` (admin, oficina, supervisor y técnicos, con contraseñas al azar; esa carpeta no va al repositorio).

**Por qué es el mismo compose de producción.** `docker-compose.preproduccion.yml` no es un compose aparte: va encima de `docker-compose.prod.yml` y solo le agrega una base local y puertos en `127.0.0.1`. Si alguien suma un servicio o una variable obligatoria al de producción, revienta en la PC y no en el VPS.

**Qué prueba:**

- que las imágenes se construyen, incluido el `pnpm build` del frontend (un error que `vite dev` no muestra y Dokploy sí);
- que `docker-compose.prod.yml` arranca con todas sus variables;
- que **las migraciones nuevas entran sobre una base con datos**: `actualizar` corre `cli/migrar_asistente.py --aplicar` y el backend aplica las de Django al arrancar, sobre 600 conversaciones que ya estaban. Si una migración choca con datos existentes, falla acá;
- que la pantalla funciona con gunicorn, adapter-node y `ENV_TYPE=prod`, no con los servidores de desarrollo;
- y la prueba de carga corre contra este mismo entorno (`pruebas-carga/laboratorio.sh`).

**Qué no prueba**, y por qué no hace daño:

- **WispHub**: simulado (`WISPHUB_MODO_REAL=false`). Las respuestas reales se prueban en producción con herramientas de lectura.
- **El agente**: las claves de OpenAI y DeepSeek son falsas y no contesta. Para probarlo se ponen las claves a mano en `.preproduccion/variables.env` y se corre `actualizar`; cuesta lo mismo que en producción.
- **WhatsApp**: la config sale del YAML del repositorio, que no trae las credenciales de Meta, así que no se le escribe a nadie.
- **Los correos**: `FRONTEND_URL` es un dominio `.invalid` a propósito, porque el backend en modo producción no acepta `localhost`. Un enlace mandado por correo no funciona.
- **La app de campo en un teléfono**: los puertos solo escuchan en `127.0.0.1`. Un teléfono en la misma red necesitaría publicarlos en la IP de la PC.

### Idéntica a producción: el mismo código y una copia de los datos

`arriba` arma la base vacía con 600 chats inventados. Para tener **el código y los datos de producción**:

```bash
git switch --detach origin/fix/integracion-wisphub        # el código que corre en producción
bash scripts/preproduccion.sh abajo
bash scripts/preproduccion.sh arriba                      # la estructura de ese código
bash scripts/preproduccion.sh copiar-produccion C:/wisphub/dexter/.env
```

`copiar-produccion` recibe un `.env` que tenga las cinco `DB*` de producción. Lee solo esas cinco líneas y no las imprime. Hace un `pg_dump` de **solo datos** de `public` y `asistente` (en producción solo lee), vacía la base local y los carga. Después vuelve a agregar las cuentas de prueba a la empresa, así que también se puede entrar con las cuentas reales.

- **Se niega si la preproducción no se armó con el commit de producción**: los datos de un código entran solo en la estructura de ese mismo código.
- **No copia `asistente.tenant_secrets`** (credenciales de WhatsApp, WispHub y demás). Además están cifradas con la `SECRETOS_CLAVE_MAESTRA` de producción, que la copia no tiene. Con datos reales y sin credenciales, nada sale de la PC: el motor no puede escribirle a un cliente.
- **Quedan datos reales de clientes en la PC.** `abajo` los borra.
- La base local es Postgres 17, igual que el Supabase de producción.

Para probar **tu cambio sobre los datos reales** (la prueba más parecida a subirlo):

```bash
git switch <tu rama>
bash scripts/preproduccion.sh actualizar
```

Igual a producción **no** queda en una sola cosa, a propósito: las conexiones afuera. WispHub simulado, claves de modelo falsas y sin WhatsApp. Con datos reales, cualquiera de las tres le hablaría a un cliente de verdad.

### El camino de un cambio

1. **Rama propia**, nacida de la de despliegue: `git switch -c feat/<algo> origin/fix/integracion-wisphub`.
2. **Desarrollar** con el compose de desarrollo (`docker compose up`), que recarga más rápido. Que el `.env` de la raíz **no** tenga las cinco líneas `DB*` que lo apuntan a la base real (§«Desarrollo local contra la base real»): con ellas, una migración a medio hacer se aplica en producción al arrancar.
3. **Antes de subir**: `bash scripts/preproduccion.sh actualizar`, entrar en `localhost:3300` y hacer lo que hace la persona que va a usar el cambio. Correr las guardas (`tests/`, y `cli/evaluar.py` si se tocó un prompt).
4. **Recién ahí**, fusionar en `fix/integracion-wisphub` y empujar. Ese push es el despliegue.

### Lo que sigue: staging en un servidor

La preproducción vive en una PC. Un **staging** es lo mismo, pero en un servidor y con dominio, para que otra persona pruebe desde el navegador o el teléfono antes de que llegue a producción. No hace falta otro compose:

- **Un segundo servicio Compose en Dokploy**, con el mismo `docker-compose.prod.yml`, la rama `staging` y *Autodeploy* encendido. Un push a `staging` despliega staging, nunca producción.
- **Las variables cambian en cinco cosas**: base propia (nunca la de producción), dominios propios (`staging.<dominio de Dexter>`), secretos propios, `WISPHUB_MODO_REAL=false` y ninguna credencial de Meta en su config.
- **Dónde**: conviene un VPS chico aparte. En el mismo VPS, cada despliegue de staging compila el frontend con la memoria que usa producción (§1), y la prueba de carga del 24/11 mostró que lo primero que se llena es la base, que es compartida.

## Procedimiento

### 1. Antes de nada: swap

El servidor tiene 11 GB y **cero swap**. Sin swap el kernel no degrada, mata — y elige por su heurística, no por importancia. Compilar el frontend con Node es justo el momento de mayor consumo.

```
fallocate -l 4G /swapfile && chmod 600 /swapfile
mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
sysctl -w vm.swappiness=10 && echo 'vm.swappiness=10' >> /etc/sysctl.conf
```

`swappiness=10` hace que solo se use bajo presión real: es red de seguridad, no memoria de trabajo.

### 2. El servicio en Dokploy

**Create Service → Compose** (no *Application*: eso es para un solo contenedor).

| Campo | Valor |
|---|---|
| Repository | `sistemas2026-hub/crm-agentico` |
| Branch | `fix/integracion-wisphub` |
| Compose Path | `./docker-compose.prod.yml` |
| Trigger Type | **On Push** (`Autodeploy` encendido) — ver abajo |

⚠️ **El Compose Path importa.** `docker-compose.yml` es el de desarrollo: trae un Postgres local y publica el 5432, que en el VPS ya ocupa el pooler del Supabase viejo. Desplegar ese da `address already in use`.

⚠️ **Un `git push` a esa rama SALE A PRODUCCIÓN.** `Autodeploy` está encendido a propósito (confirmado el 15/08/2026). No hay paso intermedio ni nadie que apruebe: se empuja y se despliega.

Y esa rama la comparten dos personas, así que el commit de cualquiera redespliega el servicio del otro. La consecuencia práctica: **las guardas se corren ANTES de empujar, no después** — `tests/`, y `cli/evaluar.py` si se tocó un prompt, un catálogo o un modelo. Un push con algo roto no espera a que alguien lo revise.

Esta advertencia decía lo contrario hasta hoy (afirmaba que el disparador era manual). Estuvo desactualizada un tiempo indeterminado, y sirvió para razonar mal sobre por qué producción se comportaba distinto al motor local: se dio por hecho que allá había código viejo cuando ya estaba desplegado. **Si el disparador se cambia, hay que cambiar esta línea en el mismo momento.**

⚠️ **Un cambio de CONFIGURACIÓN no es un despliegue** — pero desde el 25/08/2026 tampoco necesita un reinicio. `nucleo/canales/api.py` cachea la config por proceso (`_configs`), y **recomprueba la versión en la base cada `SEGUNDOS_ENTRE_COMPROBACIONES = 15`**: si la base tiene una versión más nueva, la recarga sola. Los endpoints del editor además llaman a `olvidar_config()` al guardar, así que lo que se edita desde la interfaz se ve al instante; lo que se escribe desde un script o desde otra máquina (`cli/cargar_config.py`, `editor._editar`) tarda a lo sumo esos 15 segundos.

> Esta advertencia decía lo contrario hasta el 02/09/2026: afirmaba que un cambio escrito desde un script exigía reiniciar el motor. Era cierto **antes** de que existiera esa comprobación, y quedó sin actualizar cuando se agregó — el síntoma que describía (la base dice v36 y el agente contesta como en v35) es justamente lo que ese chequeo vino a resolver. Si el intervalo se cambia o se quita, hay que cambiar esta línea en el mismo momento.

⚠️ **Subir configuración a producción NO se hace con `cli/cargar_config.py`.** El YAML del repositorio **no es un superconjunto** de lo que hay en la base: hay campos que se pueblan en caliente y que el archivo no tiene. Medido el 02/09/2026 comparando producción (v98) contra `tenants/rapilink.config.yaml` — de 8 diferencias, 2 eran `localidades` (**128 entradas**, cargadas el 29/08) y `localidades_actualizado_en`. Una carga completa las habría vaciado sin decir nada: el cargador protege los ROLES creados desde la interfaz, y nada más.

Para un cambio en producción, cambio quirúrgico con `nucleo/config/editor.py::_editar(tenant, mutar)` — lee la config vigente, aplica solo esa mutación, valida el resultado entero y sube `config_version`, todo en una transacción con la fila bloqueada y rollback ante cualquier error. Antes de escribir, comparar campo por campo (`fuente.cargar(slug)` contra `cargar_config(ruta)`) y mirar **qué cambia además de lo que se quiso cambiar**.

⚠️ **Y el ORDEN importa cuando el cambio agrega campos nuevos al schema: primero el código, después la config.** `Base` usa `extra="forbid"` (`nucleo/config/schema.py`), así que una config con campos que el código desplegado no conoce deja al motor **sin poder leer su propia configuración**. Al revés es inofensivo: código nuevo con config vieja funciona, porque los campos nuevos tienen valor por defecto.

### 3. Variables

Van en la sección **Environment** del servicio. **Veinte** son obligatorias; el despliegue se detiene nombrando la que falte, antes de construir nada. Péguelas todas de una vez — **Compose se para en la primera**, así que ir agregándolas de a una es un redespliegue por variable.

```
DBHOST=crm.rapilinksas.co
DBPORT=5433
DBNAME=postgres
DBUSER=postgres.<tenant-id-del-pooler>
DBPASSWORD=

SECRET_KEY=

ALLOWED_HOSTS=agent-api.rapilinksas.co
DOMAIN_NAME=https://agent-api.rapilinksas.co
PUBLIC_DJANGO_API_URL=https://agent-api.rapilinksas.co
CORS_ALLOWED_ORIGINS=https://agent.rapilinksas.co
CSRF_TRUSTED_ORIGINS=https://agent.rapilinksas.co,https://agent-api.rapilinksas.co
FRONTEND_URL=https://agent.rapilinksas.co

ADMIN_EMAIL=
ADMIN_PASSWORD=

WISPHUB_API_KEY=
WISPHUB_BASE_URL=https://api.wisphub.io
WISPHUB_MODO_REAL=true
DEEPSEEK_API_KEY=
OPENAI_API_KEY=
BOTTLECRM_API_TOKEN=

SECRETOS_CLAVE_MAESTRA=

DEFAULT_FROM_EMAIL=noreply@rapilinksas.co
```

La empresa **no** está en esta lista (31/10/2026): hasta ese día `ASISTENTE_TENANT` ataba el frontend y el backend a una sola empresa por instalación. Hoy los dos la sacan de la organización de quien entra o del objeto que se trata, y se la preguntan al motor. La URL del motor tampoco: la fija el compose (`http://motor:5000`), que es quien conoce el nombre del servicio.

`SECRETOS_CLAVE_MAESTRA` descifra las credenciales por empresa (`asistente.tenant_secrets`). Tiene que ser **la misma** que la del `.env` de desarrollo, o lo que se cargue desde una máquina no se descifra en la otra. Se genera una vez con:

```
py -3.13 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

**Si se pierde, no hay forma de recuperar los valores**: hay que volver a cargar todas las credenciales a mano. Es la propiedad buscada, no un descuido — guardala donde guardes las demás.

`OPENAI_API_KEY` vectoriza el corpus (`nucleo/recuperacion/embeddings.py`, `text-embedding-3-large`). Reemplaza a Ollama local desde agosto 2026 — sin ella el motor arranca igual, pero cada pregunta se responde sin contexto documental y queda `[rag] no se pudo recuperar contexto` en el log.

`BOTTLECRM_API_TOKEN` lo usa el motor para abrir el ticket al escalar una conversación y para comprobar si ese caso sigue abierto. Sin él, el bot escala y el ticket nunca se crea.

`PERMITIR_AUTORREGISTRO` **no está en la lista a propósito**, y tampoco en `docker-compose.prod.yml`: sin ella el registro está cerrado (23/10/2026). Ningún inicio de sesión —enlace mágico, código, Google— crea una cuenta; las cuentas las crea un administrador desde Equipo, y una organización solo la crea un superusuario. Hasta ese día cualquier correo conseguía una cuenta y con ella una organización propia como ADMIN en producción. Prenderla (`true`) exige agregarla al bloque `environment` del `backend` en el compose; es una decisión de producto, no de despliegue. Ver `crm/settings.py` y `common/tests/test_registro_cerrado.py`.

Los valores vacíos salen del `.env` local, salvo `SECRET_KEY`, que se genera nuevo y **nunca** se reutiliza el de desarrollo:

```
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

El patrón que más confunde: todas miran al **backend** excepto `CORS_ALLOWED_ORIGINS`, que mira al **frontend** — es la lista de quién tiene permiso de llamarlo. Y `ALLOWED_HOSTS` va sin `https://`; las demás con él.

**`AUTONOMIA_2_ACTIVA` — opcional, y sin ella el sistema no actúa solo** (02/11/2026). Con `1`, el motor abre la etapa de autonomía; sin ella, `frontera` frena **toda** escritura autónoma y **toda** irreversible, también las que aprueba una persona (el reinicio de la ONU, el cierre del Supervisor, la autonomía ganada). Hasta el 02/11 no figuraba en `docker-compose.prod.yml`, así que no llegaba aunque se cargara aquí. No alcanza sola: además tienen que estar el interruptor reactivado y el techo (`cli/autonomia.py`), B-7: aplicar `supabase/operador/cerrar_b7_secreto_jwt.sql` como superusuario del Postgres de Supabase (no va por el ledger: lo trabaría si su rol no es dueño de la base) y reiniciar el pooler y el CRM. **Decidido el 02/11/2026: sin rotar el secreto todavía.** Leerlo exigía credenciales de la base, que ya dan acceso total sin él; PostgREST está cerrado en Kong; y el riesgo mayor son las contraseñas de la base que quedaron en transcripciones. La rotación de `JWT_SECRET` (con `ANON_KEY` y `SERVICE_ROLE_KEY`, que nada de Dexter usa) va junto con la de esas contraseñas, como una sola tarea de seguridad pendiente y la autorización de cada herramienta (`cli/autorizar_herramienta.py`). Ver PRD §8.18.

**`CAMPO_REVISION_VIDA_SEGUNDOS` — opcional, y es un interruptor** (22/11/2026, PRD §8.33). Cuántos segundos vale la revisión del cierre de una orden sin recalcularse en la pantalla de Programación. Sin ponerla vale `60`; el tope es `600`. **Con `0` se recalcula en cada pedido, como antes**: es lo que se pone si una tarjeta llegara a mostrar algo viejo, y se quita cuando se entienda por qué. La lee solo el servicio `backend`, y está declarada en `docker-compose.prod.yml` porque ese servicio recibe una lista explícita de variables: una que no figura ahí no llega aunque esté en Dokploy (guarda: `tests/test_perilla_de_la_revision_declarada.py`). Para medir si conviene subirla, dentro del contenedor del backend: `python manage.py medir_programacion` — no escribe en la base y su salida son cuentas y milisegundos, sin datos de ningún cliente.

**`DB_POOL` y `DB_POOL_MAXIMO` — el pool de conexiones del motor, opcionales** (11/11/2026, PRD §8.21). Sin ponerlas, el motor reutiliza conexiones a la base con un pool de hasta 16 por proceso (`nucleo/persistencia/db.py`, «EL POOL DE CONEXIONES»); `DB_POOL=0` lo apaga y vuelve a una conexión por lectura, que es lo que hacía hasta ese día. Dos cosas que hay que saber: (1) el `max_size` del pool **tiene que caber en el `default_pool_size` de Supavisor** para ese tenant del pooler — si el pooler empieza a rechazar o encolar conexiones tras un despliegue, bajar `DB_POOL_MAXIMO` antes que nada; (2) el motor corre con `--threads 16` desde la misma fecha (`docker-compose.prod.yml`), y el pool va a la par: subir uno sin el otro no sirve. La confirmación de que el cambio rindió **no se mide desde afuera**: es la duración por pedido del log de acceso del motor (`%(L)s`) para `GET /conversaciones` y `/conversaciones/<id>/...`, antes y después.

**La autonomía por agente (`supabase/202611021200_autonomia_por_agente.sql`) — dos reglas de operación.** (1) **La migración va ANTES del push** del código que la usa: sin la columna `rol` el motor falla cerrado y nada sale solo. (2) **Antes de volver a código anterior a `cf0a64fe`, detener la autonomía**: `py -3.13 cli/autonomia.py <tenant> --detener --actor ... --motivo "vuelta atrás"`. El código viejo no mira el agente y tomaría la última fila de la herramienta —de cualquier agente— como si valiera para todos. Después de volver, retirar lo que corresponda y recién ahí reactivar.

### 4. Dominios

**Uno por servicio.** Traefik enruta por nombre de host, así que dos servicios no pueden compartir dominio.

| Dominio | Servicio | Puerto |
|---|---|---|
| `agent.rapilinksas.co` | `frontend` | **3000** |
| `agent-api.rapilinksas.co` | `backend` | 8000 |

⚠️ **Después de crear o editar un dominio hay que redesplegar.** Dokploy escribe las etiquetas de Traefik al recrear los contenedores, no al guardar el formulario. Guardar y quedarse esperando es media hora perdida — y el síntoma es un 404 de Traefik que parece un problema de DNS.

⚠️ **Si sale `UNAUTHORIZED` en rojo al guardar**, es la sesión de Dokploy caducada, no la configuración. Recargar la página, volver a entrar, repetir.

**Cómo leer los errores de Traefik**, que es lo que más tiempo ahorra:

| Respuesta | Significa |
|---|---|
| `404 page not found` en texto plano, sin cabecera `Server` | Traefik no tiene ruta para ese host: falta el dominio, o falta redesplegar |
| `502 Bad Gateway` | Sí hay ruta, pero el destino no responde: contenedor caído, puerto equivocado, o el contenedor no comparte red con Traefik |
| Respuesta con `server: gunicorn` | Ya llegó a la aplicación; el problema, si lo hay, es de la aplicación |

Para saber qué contenedor reclama un dominio y en qué redes está:

```
docker ps --format '{{.Names}}' | while read c; do
  if docker inspect "$c" --format '{{json .Config.Labels}}' 2>/dev/null | grep -q 'TU-DOMINIO'; then
    echo "=== $c ==="
    docker inspect "$c" --format '{{json .Config.Labels}}' | tr ',' '\n' \
      | grep -iE 'rule|loadbalancer.server.port|docker.network'
    echo "  redes: $(docker inspect "$c" --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}')"
  fi
done
```

### 4.b El Studio de Supabase

Va aparte, en el proyecto del Supabase (`automatizacion-rp-supabase-dgimpk`), no en el nuestro:

| Dominio | Servicio | Puerto |
|---|---|---|
| `crm.rapilinksas.co` | **`kong`** | 8000 |

El servicio es `kong`, la pasarela de API — **no `db`**. Apuntarlo a `db` da 502 permanente: Postgres escucha en 5432 y no tiene nada en el 8000. Ya pasó una vez.

Al entrar pide usuario y contraseña: son `DASHBOARD_USERNAME` y `DASHBOARD_PASSWORD` de las variables de ese proyecto.

### 4.b.1 Lo que ese dominio NO debe publicar — contención y hardening del 15/09/2026

`crm.rapilinksas.co` apunta a Kong, y Kong no publica solo el Studio: la plantilla de Supabase trae también `/rest/v1` (PostgREST), `/graphql/v1`, `/auth/v1`, `/realtime/v1`, `/storage/v1` y `/functions/v1`. Dexter no usa ninguno (ver el principio de este documento), pero estaban abiertos.

**Lo que se encontró.** Los default privileges de Supabase le dan a `anon` y `authenticated` CRUD sobre **todas** las tablas de `public` — medidas 129, de las cuales 69 sin RLS — y `PGRST_DB_SCHEMAS` incluía `public`. Con la clave `anon` se podía leer y escribir la base del CRM por HTTP. Además el registro de GoTrue estaba abierto con `phone_autoconfirm=true` y sin proveedor de SMS: con la misma clave cualquiera obtenía un token `authenticated` sin verificar nada.

**Lo que se hizo:**

| Hora (Bogotá) | Cambio | Dónde vive |
|---|---|---|
| 07:27 | Comentados los servicios `rest-v1` y `graphql-v1` de Kong (encabezado `# CONTENCION 15/09/2026`); reiniciado **solo** `kong-1` | `/etc/dokploy/compose/automatizacion-rp-supabase-dgimpk/files/volumes/api/kong.yml` (respaldo en `/root/kong.yml.antes-contencion-20260915142704`) |
| 08:07 | `DISABLE_SIGNUP=true` y `ENABLE_PHONE_SIGNUP=false`; redeploy (solo se recreó `auth-1`) | Variables del proyecto Supabase en Dokploy |
| 10:26–10:27 | Revocados en la base los privilegios de `anon` y `authenticated` sobre `public`, y los default privileges que se los volvían a dar | Catálogo de Postgres; SQL en `supabase/seguridad/` (ver abajo) |

La publicación `supabase_realtime` no tiene tablas, así que Realtime no emite cambios de `public`.

⚠️ **No se apaga el contenedor `rest`, se cierra la ruta.** `storage` lo usa por dentro (`POSTGREST_URL: http://rest:3000`, con `depends_on`), sin pasar por Kong. Detenerlo rompe Storage; quitar la ruta de Kong no.

⚠️ **Un cambio que vive solo en el servidor se puede perder sin aviso.** Kong monta ese archivo del host como `/home/kong/temp.yml` y su entrypoint genera el `kong.yml` real al arrancar. Medido: un redeploy del proyecto Supabase **no** reescribió el archivo. **No medido**: que una actualización de la plantilla de Supabase en Dokploy lo respete. Después de cualquier cambio en ese proyecto, verificar:

```
P=automatizacion-rp-supabase-dgimpk
grep -c CONTENCION /etc/dokploy/compose/$P/files/volumes/api/kong.yml                 # 1
docker exec $P-kong-1 grep -cE '^\s*url:\s*http://rest:3000' /usr/local/kong/kong.yml  # 0
curl -s -D - -o /dev/null https://crm.rapilinksas.co/rest/v1/ | grep -i www-authenticate
#   -> www-authenticate: Basic realm="service"
docker exec $P-auth-1 wget -qO- http://localhost:9999/settings                        # "disable_signup":true
```

Cómo leer el `curl`, porque engaña: con la ruta cerrada **no da 404**. La ruta del Studio (`/`, con basic-auth) atrapa todo lo que no tenga ruta propia, así que `/rest/v1/` devuelve **401 con `www-authenticate: Basic`**. Si la ruta de PostgREST volviera, también daría 401 (falta de `apikey`), pero **sin** `Basic realm="service"`. El código solo no distingue; la cabecera sí.

Para revertir la parte de Kong: `cp -a /root/kong.yml.antes-contencion-20260915142704 <archivo>` y `docker restart $P-kong-1`.

**El hardening de la base, que es lo que hace que una ruta reabierta no vuelva a dar acceso.** Cerrar Kong deja a `anon` y `authenticated` sin camino HTTP; quitarles el permiso deja sin nada que alcanzar si el camino vuelve. Aplicado el 15/09/2026 con los dos SQL de `supabase/seguridad/`, bytes exactos del commit `960408d`, por conexión directa a Postgres (túnel SSH al contenedor `db`, **no** Supavisor) con `statement_timeout=30s` y `lock_timeout=1s`:

1. `revocar_data_api_postgres.sql`, como `postgres`: relaciones, funciones propias, USAGE directo del schema y los default privileges de `postgres` en `public`.
2. `revocar_data_api_supabase_admin.sql`, como `supabase_admin`: sus default privileges en `public` y el EXECUTE directo sobre las funciones de extensión, que `postgres` no puede tocar.

Cada uno es una transacción con postcondiciones que miden el efecto y exigen que ninguna otra ACL cambie: si algo falla, no queda nada. Antes se probaron sobre la imagen exacta de producción (`tests/test_revocar_data_api.py`).

Medido después, en producción: `anon` y `authenticated` pasaron de 129 tablas y 51 secuencias a **0 y 0**; se quitaron 2718 entradas de ACL, exactamente las suyas en `public`; los default privileges de `postgres` y `supabase_admin` en `public` ya no los nombran; `crm_user`, `motor_user`, `service_role` y `PUBLIC` quedaron idénticos. Prueba de humo: contenedores arriba, `/login` 200, `/admin/` 302, motor `/salud` 200, y 0 errores de permisos en backend, celery-worker, celery-beat, motor y motor-reloj.

Lo que **no** cambia, a propósito: `PUBLIC` conserva USAGE sobre `public` y EXECUTE sobre las funciones de `vector` y `pg_trgm`, así que `anon` también. Son funciones de cálculo que no leen tablas; quitárselo a `PUBLIC` afecta a todos los roles.

Para verificar (solo catálogo, como `postgres`, sin leer filas):

```sql
select r.rol,
       count(*) filter (where c.relkind in ('r','v','m','p','f')
         and has_table_privilege(r.rol, c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')) as relaciones,
       count(*) filter (where c.relkind = 'S' and has_sequence_privilege(r.rol, c.oid, 'USAGE,SELECT,UPDATE')) as secuencias
from pg_class c join pg_namespace n on n.oid = c.relnamespace
cross join (values ('anon'), ('authenticated')) r(rol)
where n.nspname = 'public'
group by 1;                                      -- esperado: 0 y 0 en las dos filas

select pg_get_userbyid(d.defaclrole), d.defaclobjtype
from pg_default_acl d cross join lateral aclexplode(d.defaclacl) a
where d.defaclnamespace = 'public'::regnamespace
  and a.grantee in ('anon'::regrole, 'authenticated'::regrole);   -- esperado: ninguna fila
```

⚠️ **Después de actualizar la imagen o la plantilla de Supabase, correr las dos consultas y la verificación de Kong de arriba.** Una actualización puede traer migraciones de plataforma que vuelvan a conceder a `anon`/`authenticated`, igual que puede reponer las rutas. Los dos SQL son idempotentes: si reaparece algo, se vuelven a correr, en el mismo orden y con los mismos roles.

**Reversión: no hay un SQL de reversa en el repo, a propósito.** Devolverle a `anon` el acceso a `public` es reabrir el incidente. Si alguna vez hiciera falta, quien aplicó el cambio guardó fuera del repo una foto completa de las ACL previas, y de ahí se arma el `GRANT` puntual que haga falta, con autorización.

**Lo que esto NO cierra, pendiente:**

- El Studio sigue publicado por HTTP detrás de basic-auth. Es una consola administrativa de la base; con credenciales robustas sigue siendo superficie que no hace falta exponer.
- Los puertos de Postgres/Supavisor (ver Pendientes).

`motor` y `redis` **no llevan dominio**. El frontend alcanza al motor por la red interna (`http://motor:5000`); exponerlo sería abrir el asistente a internet sin autenticación.

### 4.c El webhook de WhatsApp — la única excepción

Meta necesita una URL pública HTTPS para entregar los mensajes, así que el motor **sí** necesita un dominio. Pero solo para esa ruta:

| Dominio | Servicio | Puerto | Regla de Traefik |
|---|---|---|---|
| `motor.rapilinksas.co` | `motor` | 5000 | `Host(...) && PathPrefix(/canales/whatsapp)` |

⚠️ **No sirve reusar `agent.rapilinksas.co`.** Ese dominio apunta al **frontend** (puerto 3000), que no tiene esa ruta: la petición de Meta cae en el guardia de sesión de SvelteKit y sale un **307 a `/login`**. Meta espera el `hub.challenge` en texto plano, recibe una redirección, y muestra *«No se pudo validar la URL de devolución de llamada o el token de verificación»* — un mensaje que hace pensar en el verify token cuando el problema es que la URL nunca llegó al motor. Ya pasó una vez.

**Pasos, en este orden** (saltarse el primero hace fallar el tercero):

1. **DNS**: registro A de `motor.rapilinksas.co` → `86.48.18.185`. Comprobar con `dig +short motor.rapilinksas.co` antes de seguir; sin esto Traefik no puede emitir certificado.
2. **Variables** en Dokploy, servicio `motor`: `SECRETOS_CLAVE_MAESTRA` (obligatoria — sin ella no se descifra ninguna credencial) y `BOTTLECRM_API_TOKEN`. En `backend`, `celery-worker` y `celery-beat` no hace falta ninguna: la URL la pone el compose y la empresa sale de la organización (31/10/2026; antes se declaraba `ASISTENTE_TENANT`).
3. **Dominio** en Dokploy sobre el servicio `motor`. La regla de arriba no se escribe a mano: Dokploy la arma con los campos del formulario.

| Campo del formulario | Valor |
|---|---|
| Service Name | `motor` |
| Host | `motor.rapilinksas.co` |
| **Path** | **`/canales/whatsapp`** ← acá va el `PathPrefix`, no en un campo de regla |
| Internal Path | `/` (el valor por defecto) |
| **Strip Path** | **apagado** |
| Container Port | `5000` |

⚠️ **Strip Path tiene que quedar apagado.** Encendido, Traefik le quita `/canales/whatsapp` a la petición antes de pasarla y al motor le llega `/rapilink`, que no existe: da **404 con todo lo demás bien configurado**, y el síntoma no señala la causa. El motor espera la ruta completa, que es justo lo que `Internal Path: /` significa.

**Redesplegar después de guardar** — Dokploy escribe las etiquetas de Traefik al recrear el contenedor, no al guardar el formulario. Lo avisa él mismo en el formulario, y es el paso que más veces se olvida.

⚠️ **El `PathPrefix` no es opcional.** Sin él, el mismo dominio publica `/chat`, `/agentes` y `/agentes/catalogo`, que no piden autenticación de ninguna clase: cualquiera podría conversar con el asistente a costa de la empresa y leer cómo está configurado cada agente. La regla tiene que restringirse a `/canales/whatsapp` y nada más.

⚠️ **Y por eso el envío proactivo vive FUERA de ese prefijo.** `POST /avisos/whatsapp/<tenant>` (mandar una plantilla) y `GET /plantillas/whatsapp/<tenant>` están deliberadamente en otra ruta: la firma de Meta no los protege —quien llama no es Meta, es una tarea interna del CRM por la red del compose— así que si cayeran bajo `/canales/whatsapp` quedarían expuestos a internet **sin autenticación de ninguna clase**, y cualquiera podría mandarle mensajes a los clientes de la empresa desde su número. Si algún día hay que exponerlos, necesitan autenticación propia primero.

La autenticación de esa ruta no es un token de sesión sino **la firma del cuerpo**: Meta firma cada entrega con el App Secret (`X-Hub-Signature-256`) y el motor rechaza con 401 lo que no valide. Falla cerrado — si no puede resolver el secreto (base caída incluida), tampoco procesa.

En Meta, la URL de callback se registra como `https://motor.rapilinksas.co/canales/whatsapp/rapilink` (el último segmento es el slug del tenant, así que un segundo ISP entra por la misma infraestructura sin tocar nada).

**La URL ya no se arma a mano (31/10/2026).** Con `WEBHOOK_BASE_URL` cargada en Dokploy (el dominio de arriba, con o sin `https://`), Ajustes → WhatsApp le muestra a cada empresa su URL entera, lista para copiar. Sin ella, la pantalla vuelve a pedir el dominio. Es un dato de la **instalación**, no de la empresa: todas llegan por el mismo dominio, cada una por su slug.

### 4.d Mudarse al dominio de Dexter — sin cortar nada

Los dominios de arriba llevan la marca del primer cliente (`rapilinksas.co`). El cambio al dominio de Dexter es **solo de operación**: ningún dominio de producción está escrito en el código (medido el 31/10/2026, `grep` sobre `nucleo/`, `django-crm/` y la app). Lo que sí hay es gente y aparatos que conocen el dominio viejo, así que **el viejo y el nuevo conviven** hasta que nadie use el viejo.

**Orden, y por qué ese orden:**

1. **DNS** de los tres nombres nuevos (frontend, backend y webhook del motor) → la IP del servidor. `dig +short <nombre>` antes de seguir: sin DNS, Traefik no emite certificado.
2. **Dokploy: agregar** el dominio nuevo a cada servicio, **sin borrar el viejo** (Traefik acepta varios por servicio). En `motor`, con el mismo formulario de §4.c: Path `/canales/whatsapp`, Strip Path apagado. Redesplegar.
3. **Variables** en Dokploy. Las que aceptan lista llevan **los dos** dominios mientras dure la transición:

   | Variable | Valor durante la transición |
   |---|---|
   | `ALLOWED_HOSTS` | backend viejo **y** nuevo, sin `https://` |
   | `CSRF_TRUSTED_ORIGINS` | los cuatro (front y back, viejos y nuevos), con `https://` |
   | `CORS_ALLOWED_ORIGINS` | frontend viejo **y** nuevo |
   | `FRONTEND_URL` | el nuevo (va en los enlaces de los correos) |
   | `PUBLIC_DJANGO_API_URL` | el backend nuevo. Se lee al arrancar (`$env/dynamic/public`), no hace falta recompilar |
   | `SESSION_COOKIE_DOMAIN` | solo si estaba puesta: el dominio nuevo |
   | `WEBHOOK_BASE_URL` | el webhook nuevo |
   | `DEFAULT_FROM_EMAIL` | el remitente de Dexter. Su valor por defecto en el compose todavía es `noreply@rapilinksas.co`. El dominio del remitente necesita SPF/DKIM, o los correos caen en spam |

4. **Meta, empresa por empresa.** En la App de cada una → WhatsApp → Configuration → Callback URL: la URL nueva (copiarla de Ajustes → WhatsApp), con el **mismo** verify token → «Verify and save». Meta hace el handshake en ese momento, y desde ahí entrega al dominio nuevo. Cuál empresa ya cambió se ve en el registro de acceso del motor: por qué dominio entra su `POST /canales/whatsapp/<slug>`.
5. **App de campo.** La dirección del servidor **se guarda en cada teléfono** al iniciar sesión, y el botón «restablecer» vuelve al servidor con el que se compiló esa copia (`--dart-define=BACKEND_URL=...`). Recompilar con el backend nuevo y distribuirla. Los teléfonos que no actualicen siguen yendo al viejo, y por eso el viejo no se apaga todavía.
6. **El enlace de los avisos al técnico** (`url_base_app`, en Ajustes → Canales → Avisos de cada organización): si apuntaba al dominio viejo, cambiarlo.
7. **Recién entonces, retirar el viejo**: cuando su registro de acceso lleve días sin una entrega de Meta ni una petición de la app. Quitarlo primero de las variables y después del dominio en Dokploy, y redesplegar.

Saltarse el paso 2 antes del 4 deja a Meta validando contra un host sin ruta: el handshake falla con el mensaje engañoso de §4.c.

**Cómo saber en qué paso se quedó**, sin adivinar. Medido el 12/08/2026 con el dominio creado a medias:

```
curl -sk -o /dev/null -w "%{http_code} %{remote_ip}\n" https://motor.rapilinksas.co/salud
```

| Lo que sale | Dónde está el problema |
|---|---|
| `curl: (6)` no resuelve | Falta el DNS (paso 1) |
| IP correcta, pero **`404` y falla el certificado** | DNS ok, Traefik **sin ruta para ese host**: falta crear el dominio, o falta **redesplegar**. El certificado no existe porque Traefik solo lo pide cuando el router existe — el fallo de TLS es consecuencia, no causa |
| `404` con certificado válido | Hay ruta y `PathPrefix` está bien: `/salud` **debe** dar 404. Probar el handshake de abajo |
| `502` | Hay ruta pero el contenedor no responde: puerto equivocado (tiene que ser 5000) o el motor está caído |

El `404` de Traefik se reconoce por el cuerpo `404 page not found` en texto plano, `Content-Length: 19` y **sin cabecera `Server`**. Si viniera del motor sería un JSON.

Comprobar el alta antes de darla en Meta — tiene que devolver `12345` en texto plano:

```
curl "https://motor.rapilinksas.co/canales/whatsapp/rapilink?hub.mode=subscribe&hub.verify_token=<el-verify-token>&hub.challenge=12345"
```

Y que lo demás **no** esté publicado (404 de Traefik, no una respuesta del motor):

```
curl -s -o /dev/null -w "%{http_code}\n" https://motor.rapilinksas.co/salud   # 404 esperado
```

### Credenciales de WhatsApp

Se cargan **por empresa y cifradas** en `asistente.tenant_secrets` (ver `nucleo/seguridad/secretos.py`), no en el `.env`. El YAML solo guarda los nombres:

| Nombre | De dónde sale en Meta |
|---|---|
| `WHATSAPP_PHONE_NUMBER_ID` | WhatsApp → API Setup. Es el ID del emisor, **no el teléfono** |
| `WHATSAPP_TOKEN` | System User → token **permanente**. El de la consola dura 24 h |
| `WHATSAPP_WABA_ID` | WhatsApp Business Account ID. Solo hace falta para plantillas |
| `WHATSAPP_APP_SECRET` | App → Settings → Basic. Firma los webhooks |
| `WHATSAPP_VERIFY_TOKEN` | **Lo inventa la empresa.** Solo se usa en el handshake de alta |

### `RAMA_DESPLIEGUE` — hace falta en la máquina desde la que se carga config

```
RAMA_DESPLIEGUE=fix/integracion-wisphub
```

Es la rama cuyo push **despliega**. La usan las guardas de `cli/cargar_config.py`
y del editor de agentes para contestar una sola pregunta: *¿el código que
entiende esta configuración ya está corriendo?* Si la configuración estrena un
campo del esquema y el código todavía no está desplegado, el motor no puede
leer su propia configuración —los modelos usan `extra="forbid"`— y **deja de
atender**. Pasó el 03/09/2026.

Sin esta variable la comprobación cae al remoto de la rama actual, que se
satisface empujando a una rama de trabajo sin desplegar nada. Las guardas lo
avisan en vez de degradarse en silencio, pero avisar no es comprobar:
**ponerla**.

No tiene valor por defecto a propósito. El nombre de la rama es de esta
instalación, y escribirlo en `nucleo/` metía el nombre de un proveedor en el
motor genérico — lo rechazó `tests/test_nucleo_sin_tenants.py`.

En el contenedor productivo no hace falta: no hay repositorio git, y sin copia
local el desfase que estas guardas persiguen no puede existir.


La única que sigue en el `.env` (y en las variables de Dokploy) es `SECRETOS_CLAVE_MAESTRA`, que es la que descifra las demás. **Si se pierde hay que volver a cargar todos los secretos a mano** — no hay forma de recuperarlos, y esa es la propiedad buscada. Generarla con:

```
py -3.13 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Permisos que el System User necesita: `whatsapp_business_messaging` y `whatsapp_business_management`.

### Plantillas y avisos proactivos

Fuera de las 24 h desde el último mensaje del cliente, WhatsApp solo acepta **plantillas aprobadas por Meta**. La configuración mapea una clave interna al nombre registrado (`plantillas: {aviso_mora: recordatorio_pago_v3}`) para que el código diga `aviso_mora` y cada empresa lo resuelva a lo suyo.

Antes de confiar en una plantilla, comprobar que Meta la aprobó de verdad — devuelve `declaradas_sin_aprobar`, que es lo único que hay que mirar:

```
curl "http://motor:5000/plantillas/whatsapp/rapilink"   # desde dentro de la red del compose
```

Una plantilla declarada en el YAML que Meta nunca aprobó falla recién al mandar el primer aviso, y a esa altura ya hay un cliente que no se enteró de su corte.

**Baja de avisos.** Un cliente que escribe `baja` (o `stop`, configurable) deja de recibir mensajes proactivos; `alta` lo revierte. No es cortesía: la Ley 1581 le da al titular el derecho a revocar la autorización, y por el lado de WhatsApp, un número que quiere dejar de recibir y no puede **bloquea** — y los bloqueos le bajan la reputación al número de la empresa, y con ella el límite de envío. La baja **no** corta la atención: si después escribe, se le contesta. Sin la **verificación del negocio** en Business Manager el número queda limitado a 250 conversaciones/día y no se aprueban plantillas. Y el número **no puede estar en uso en la app normal de WhatsApp**: hay que borrarlo de ahí o migrarlo, no se puede tener en los dos lados.

El puerto del frontend es 3000, no 5173: con el build de producción manda adapter-node. El 5173 es del servidor de Vite, que quedó solo en desarrollo.

Ambos dominios necesitan DNS apuntando al servidor **antes** de desplegar, o Traefik no puede emitir certificado:

```
dig +short agent.rapilinksas.co agent-api.rapilinksas.co
```

### 5. Después del primer despliegue

**Sincronizar la configuración del tenant. Redesplegar NO la actualiza.** El motor lee la configuración de `asistente.tenant_config`, no del YAML del repo: el contenedor puede tener código nuevo y seguir corriendo con roles, herramientas y modelos viejos. Nada avisa — el asistente contesta igual, solo que con menos herramientas de las que el repo cree que tiene.

```
py -3.13 cli/cargar_config.py --ver rapilink        # que hay hoy en la base
py -3.13 cli/cargar_config.py tenants/rapilink.config.yaml
```

⚠️ **Esto ya causó un bug que costó medio día.** En agosto 2026 la base estaba en v14 y le faltaba `confirmar_identidad` en el rol `cliente_final`. El síntoma: un cliente confirmaba su identidad por WhatsApp y el bot respondía *"no tengo la herramienta para cerrar ese paso"* y escalaba a un humano. Se persiguió como un problema de prompt —el modelo **decía la verdad**, no alucinaba: esa herramienta no existía en la configuración que él veía—. Comparar el YAML contra la base habría dado la respuesta en un minuto.

La carga **se niega** a pisar roles que solo existan en la base y nombra cuál (los roles también se editan desde `/agentes`, y esas ediciones viven ahí). Si aparece esa negativa, hay dos caminos, y hay que elegir a conciencia:

```
py -3.13 cli/cargar_config.py --exportar rapilink            # la base gana: baja al YAML
py -3.13 cli/cargar_config.py tenants/rapilink.config.yaml --forzar   # el YAML gana
```

Antes de `--forzar`, guardá la configuración vigente — es el único respaldo que vas a tener:

```
py -3.13 cli/cargar_config.py --ver rapilink > respaldo_config.txt
```

**Cargar el corpus.** A diferencia de Ollama, la API de OpenAI no necesita bajar ningún modelo — con `OPENAI_API_KEY` puesta (ver Variables) alcanza con correr, desde cualquier máquina con el `.env` apuntando a la base real:

```
py -3.13 cli/cargar_corpus.py rapilink --forzar
```

### 6. Comprobar que quedó bien

⚠️ **Para saber si un commit LLEGÓ a producción, el sello del frontend no sirve casi nunca.** `https://agent.rapilinksas.co/_app/version.json` devuelve un número de build, y es tentador usarlo como señal de redespliegue. Solo vale para commits que tocan **`django-crm/frontend/`** — que es el `build.context` de ese servicio (`docker-compose.prod.yml`). Un commit que solo toca `nucleo/`, `tenants/` o `tests/` no invalida ninguna capa de esa imagen: Docker reusa la caché, el frontend no se reconstruye y **el sello no cambia aunque el despliegue haya salido perfecto**.

Costó 14 minutos el 02/09/2026, vigilando un número que no podía moverse. Y el error es peor que perder tiempo: "el sello no cambió" se lee como "el deploy no corrió", que es exactamente la conclusión contraria a la verdadera.

**Desde el 12/11/2026 hay una forma directa: `/salud` dice qué código está corriendo.**

```
python -c "import urllib.request as u; print(u.urlopen('http://localhost:5000/salud').read().decode())"
{"estado":"ok","codigo":"4d0f02cbb59e"}
```

La imagen del motor **no trae `curl`** (medido el 27/11/2026: `bash: curl: command not found`); Python sí.

Y en el árbol que creés desplegado:

```
py -3.13 -m nucleo.observabilidad.version
4d0f02cbb59e
```

Iguales: ese código es el que corre. Distintas: no lo es. No hay tercer resultado, y no hace falta saber qué archivo tocó el commit.

`codigo` es una huella del contenido de `nucleo/`, no el hash del commit — `.dockerignore` excluye `.git`, así que dentro del build no hay repositorio al que preguntarle, y además CLAUDE.md §11 ya decidió para la pregunta gemela que **se compara el contenido, no el hash**: un commit rebaseado o un cherry-pick dan la misma huella si el código es el mismo, que es lo que de verdad se quiere saber. Detalle en `nucleo/observabilidad/version.py`.

⚠️ **La consulta va DESDE ADENTRO**, en Dokploy → servicio `motor` → Docker Terminal. El motor **no está publicado**: se alcanza como `http://motor:5000` dentro de la red del compose. Medido el 12/11/2026 — `motor.rapilinksas.co` devuelve el 404 de Traefik (no hay ruta) y `agent-api.rapilinksas.co` es el **CRM de Django**, no el motor: su 404 dice *"The requested resource"*, que es el de Django; el de Flask dice *"The requested URL"*. Se perdieron varios minutos confundiéndolos.

---

Si el motor que mirás es viejo y no tiene `/salud` con `codigo`, la comprobación anterior sigue valiendo: mirar el archivo dentro del contenedor, en **Dokploy → servicio `motor` → Docker Terminal**:

```
grep -c <algo que solo exista en el commit nuevo> /app/nucleo/<archivo tocado>.py
```

`0` = código viejo; cualquier otro número = el commit está desplegado. Y para no confundir el contenedor de producción con el local (que monta el repo y **siempre** tiene el código nuevo), comparar el hostname del prompt contra `docker exec crm-agentico-motor-1 hostname`: si coinciden, se está mirando la máquina propia y la comprobación no dice nada.

Después, en este orden, porque cada paso descarta el anterior:

```
# 1. Los siete contenedores arriba, ninguno en Restarting
docker ps --filter "name=crm-agentico" --format "table {{.Names}}\t{{.Status}}"

# 2. Desde fuera: la interfaz, la API y el Studio
curl -s -o /dev/null -w "%{http_code}\n" https://agent.rapilinksas.co/login      # 200
curl -s -o /dev/null -w "%{http_code}\n" https://agent-api.rapilinksas.co/admin/ # 302
curl -s -o /dev/null -w "%{http_code}\n" https://crm.rapilinksas.co/             # 401

# 3. El circuito completo del asistente: embeddings, base, modelo y persistencia
docker exec <contenedor-motor> python -c "
import json, urllib.request, time
cuerpo = json.dumps({'tenant':'rapilink','rol':'tecnica',
                     'identificador_sesion':'prueba','mensaje':'hola'}).encode()
req = urllib.request.Request('http://127.0.0.1:5000/chat', data=cuerpo,
                             headers={'Content-Type':'application/json'})
t=time.time()
with urllib.request.urlopen(req, timeout=180) as r: d=json.load(r)
print(f'{time.time()-t:.1f}s'); print(d.get('respuesta','')[:300])
"
```

El paso 3 es el que vale: un 500 ahí no lo detecta ningún healthcheck, porque varios imports del motor son perezosos y solo fallan en la primera consulta real.

Y un cuarto, la primera vez que se despliega el editor de agentes — que crea y borra un rol de verdad contra la base, porque es el único camino que las pruebas locales no cubren (`tests/test_editor_config.py` valida las mutaciones sin Postgres):

```
docker exec <contenedor-motor> python -c "
import json, urllib.request, urllib.error
def pedir(metodo, ruta, cuerpo=None):
    datos = json.dumps(cuerpo).encode() if cuerpo else None
    req = urllib.request.Request(f'http://127.0.0.1:5000{ruta}', data=datos,
                                 headers={'Content-Type':'application/json'}, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return r.status, r.read()[:200]
    except urllib.error.HTTPError as e: return e.code, e.read()[:300]
print(pedir('POST', '/agentes', {'tenant':'rapilink','nombre':'prueba_editor',
      'descripcion':'Borrar despues.','orientado_a':'colaborador','herramientas':[]}))
print(pedir('DELETE', '/agentes/prueba_editor?tenant=rapilink'))
"
```

Se espera `201` y después `204`. Un `500` que mencione `psycopg` o `app_backend` es la base; un `400` es la configuración, y el texto dice cuál. Después, `py -3.13 cli/cargar_config.py --ver rapilink` debe mostrar la versión subida en dos.

### 7. Cambiar la configuración después

La configuración vive en `asistente.tenant_config` y se edita en dos lugares, así que la sincronización va en **dos sentidos**:

| Qué cambia | Dónde se hace | Cómo llega al otro lado |
|---|---|---|
| Roles y agentes | La interfaz (`/agentes`) | Ya está en la base. Bajarlo al repo con `--exportar` |
| Nombre, tono y largo del asistente | La interfaz (`/settings/asistente`) | Ídem |
| Herramientas, prompts, RAG, filtros | El YAML, en git | `cli/cargar_config.py tenants/<slug>.config.yaml` |

Lo que se edita desde la interfaz necesita `PRIVATE_ASISTENTE_URL=http://motor:5000` en el servicio `frontend` (la pone el compose). La empresa sale de la sesión (`lib/server/v2/tenant.js`), no de `PRIVATE_ASISTENTE_TENANT`, que ya no se lee. Sin la URL, las pantallas cargan pero no encuentran al asistente — y el hub de configuración las lista igual, sin valor, en vez de caerse.

```
py -3.13 cli/cargar_config.py --exportar rapilink   # base  -> archivo
py -3.13 cli/cargar_config.py tenants/rapilink.config.yaml   # archivo -> base
```

**La carga se niega a pisar roles que solo existen en la base.** Es la protección que importa: un agente creado desde la interfaz no está en git y no se recupera. Cuando pasa, el comando dice exactamente qué se perdería y sale sin tocar nada; `--exportar` primero, revisar el `git diff`, y recién ahí cargar. Si de verdad hay que descartar lo de la base, `--forzar`.

⚠️ **Esa protección cubre los ROLES y nada más.** El resto de la configuración se pisa con lo que diga el archivo, incluidos los campos que se pueblan en caliente y que el YAML no tiene — `localidades` es el caso conocido (128 entradas el 02/09/2026, y el archivo las traía vacías). Contra **producción**, entonces: comparar primero, y para un cambio acotado usar `editor._editar` en vez de la carga completa. Ver la advertencia de la sección 2, que explica el procedimiento y el orden respecto del despliegue.

**Un campo de configuración nuevo vuelve el rollback de imagen destructivo, y hay que saberlo ANTES de encenderlo.** `TenantConfig` hereda `extra="forbid"`, y `fuente.cargar` **re-lanza** el error de validación en vez de caer al YAML. Entonces: si la interfaz escribió un campo que una imagen anterior no declara, volver a esa imagen hace que **la configuración entera se rechace y el tenant deje de atender** — y el formulario que podría borrar el campo no existe en esa imagen, así que la única salida es SQL directo sobre `asistente.tenant_config`. Medido el 26/09/2026 con `sin_gestion_horas` (guarda anti-limbo) cargando el schema anterior: `extra_forbidden`, la config no valida.

Dos reglas de orden que salen de eso:

- **Al desplegar:** primero el código, y encender el interruptor nuevo **después**, cuando la imagen lleve un rato sana. Mientras nadie lo encienda, el rollback es libre.
- **Al revertir:** **apagar el campo desde la interfaz NO ALCANZA.** Ver el aviso de abajo: está medido y el procedimiento anterior dejaba al tenant sin atender.

> ### El apagado desde la interfaz NO habilita el rollback · medido el 27/09/2026
>
> Hasta hoy esta sección decía: *apagar el campo desde la interfaz, comprobar que
> se apagó, y recién entonces volver la imagen*. **Es falso**, y quien lo siguiera
> durante un incidente dejaría al tenant sin atender creyendo que hizo lo correcto.
>
> La cadena, cada paso medido sobre `sin_gestion_horas`:
>
> 1. `editor._mutar_ajustes_bandeja` hace `doc.pop("sin_gestion_horas", None)`, así
>    que del documento **sí** desaparece.
> 2. Pero `editor._editar` persiste `config.model_dump(mode="json")` — un volcado
>    del **modelo entero** — y eso **reintroduce la clave con valor `None`**, porque
>    el campo existe en el modelo con ese default. Es la deuda **D7** actuando sobre
>    un campo nuevo.
> 3. `extra="forbid"` rechaza una clave **por estar presente**, no por su valor.
>    Cargando ese documento contra el esquema de `f90d3ec`:
>
> ```
> sin_gestion_horas
>   Extra inputs are not permitted [type=extra_forbidden, input_value=None]
> ```
>
> **Cómo se reproduce** (sin base, sin credenciales, unos segundos):
>
> ```
> git archive <commit-anterior> | tar -x -C <carpeta-temporal>
> # en el árbol nuevo: apagar la banda y quedarse con el volcado
> # en el árbol viejo: TenantConfig(**ese volcado)  ->  extra_forbidden
> ```
>
> ### ARREGLADO el mismo día, y por eso el procedimiento vuelve a ser simple
>
> `editor._sin_los_que_se_borraron` hace que el volcado **respete el borrado** de una
> clave de primer nivel. Alcance mínimo a propósito: solo saca claves que (a) el
> mutador dejó fuera del documento y (b) el volcado trae en `None`. **No arregla D7**
> —el editor sigue reescribiendo los defaults anidados— sino el caso concreto en que
> esa reescritura vuelve destructivo un rollback.
>
> Verificado extrayendo el árbol de `f90d3ec` y cargando las dos versiones del
> documento contra **su** esquema:
>
> ```
> ANTES del arreglo      la RECHAZA   -> rollback destructivo
> DESPUES del arreglo    LA CARGA     -> rollback seguro
> ```
>
> Por qué sacar la clave no rompe nada: el modelo da `None` por defecto, y **nadie
> consulta estas claves dentro del JSONB por SQL** (medido). Así que desde el código
> «clave ausente» y «clave en null» se leen igual. Lo único que cambia es que una
> versión anterior puede cargar el documento.
>
> **Guarda:** `tests/test_rollback_de_config.py`, 10 afirmaciones, sin base y sin red.
> Afirma el efecto y además **el enganche por AST** —que `_editar` llame al ayudante,
> después del volcado y en una rama alcanzable—, porque la primera versión probaba el
> ayudante suelto y seguía verde con el arreglo desconectado. Tres mutaciones la matan.
>
> **Entonces el procedimiento al revertir es el que decía esta sección**, y ahora es
> verdad: apagar el campo desde la interfaz con la imagen nueva todavía arriba,
> comprobar que se apagó, y recién entonces volver la imagen.
>
> **La regla de orden de arriba sigue siendo la más barata:** no encender el campo
> hasta que la imagen lleve un rato sana, porque mientras nadie lo encienda el
> rollback es libre y no hace falta nada de esto.

La exportación conserva los comentarios del YAML — son notas de verificación en vivo, no adorno — y es idempotente: exportar dos veces seguidas no cambia el archivo, así que lo que salga en el diff es cambio real.

## Pendientes

Cosas sabidas que faltan. Cada una dice por qué importa, que es lo que no se deduce del código.

**Migración del ledger del motor `202612011200_cuando_se_resumio.sql` (01/12/2026, PRD §8.53) — antes o después del deploy, da igual.** Agrega a `asistente.conversations` cuándo y quién preparó el resumen (`resumen_en`, `resumen_por`, `resumen_origen`). El motor pregunta si las columnas existen: sin la migración, el botón «Hacer / Actualizar el resumen» de la bandeja anda igual y la franja dice «Sin registro de cuándo se preparó». Con ella, dice la hora y quién. Se aplica como las demás: `py -3.13 cli/migrar_asistente.py --estado` y `--aplicar` (ver «Credencial de migraciones»). No hace falta reiniciar el motor: lo nota solo en menos de un minuto.

**ANTES del próximo deploy del backend: la empresa ya no es una variable, y el buzón de solicitudes lo carga cada empresa (30-31/10/2026, PRD §8.17 Ola 1).** El backend Django sacaba la empresa de `MOTOR_TENANT` (y la ingesta de documentos, de `ASISTENTE_TENANT`): una por instalación, así que con dos empresas a una le servía los datos de la otra. Ahora la saca de la **organización** de cada objeto, preguntándosela al motor (`/tenant-de-organizacion/<id>`, el mismo camino que el frontend usa desde octubre). Sin eso **no sale nada**, y el síntoma no señala la causa:

| Qué | Si falta |
|---|---|
| Que la organización tenga empresa en el motor | Solicitudes no crea, completa ni cierra el ticket en WispHub; el ping y la medición de señal de la app dicen `sin_empresa`; Despacho no trae la ficha del cliente; el cierre de caso queda en `SIN_EMPRESA_EN_EL_MOTOR`; el Supervisor no razona ni consulta; un documento marcado para el asistente queda en error. **Comprobarlo apenas levante el backend** (abajo) |
| El correo que recibe las solicitudes (**no es una variable**: `Org.correo_solicitudes`, migración `common/0046`) | El correo de cada solicitud nueva, con su PDF, no sale: queda en `fallo_integracion` de la solicitud. Hasta hoy Rapilink recibía en un buzón fijo en el código (`info.rapilinksas@gmail.com`). **Después** del deploy, el administrador lo carga en Ajustes → Organización → Editar; la pantalla de Organización muestra «Falta» mientras esté vacío. Cada empresa nueva hace lo mismo al darse de alta |

Cómo comprobar la empresa de cada organización, sin leer secretos: `docker exec <backend> python manage.py shell -c "from common.models import Org; from operaciones.areas_del_tenant import tenant_de; print([(o.name, tenant_de(o)) for o in Org.objects.filter(is_active=True)])"`. Rapilink tiene que salir con `rapilink`; una organización de pruebas sin empresa sale con `''`, y eso es correcto. Para el correo, la fila «Correo que recibe las solicitudes de servicio» de Ajustes → Organización. **Nada de esto va en Dokploy**: `MOTOR_TENANT`, `ASISTENTE_TENANT` y `PRIVATE_ASISTENTE_TENANT` ya no los lee nadie y el compose no los declara; si quedan en el Environment del despliegue, no hacen nada.

**La rama `producto/tesis-de-negocio` (30-31/10/2026, PRD §8.17 Olas 1 a 3) trae, además, cuatro cosas que no se aplican solas.** En este orden:

| # | Qué | Cómo | Si se saltea |
|---|---|---|---|
| 1 | Migración del **ledger del motor** `202610310200_autonomia_ganada.sql` | `py -3.13 cli/migrar_asistente.py --estado` y `--aplicar`, con la credencial de la memoria `ledger_motor_credencial_dbuser` | Sin la tabla, `vigente()` falla cerrado: **ninguna** acción es autónoma y promover devuelve 503. No rompe nada más. Va ANTES del push (las migraciones primero, después el código que las consulta) |
| 2 | Migración del **CRM** `operaciones/0029_aviso_de_caida` | La aplica el arranque del backend como las demás de Django | «Fallas de red» da error al listar y al aprobar |
| 3 | Claves nuevas de la config de Rapilink | `py -3.13 cli/cargar_claves.py tenants/rapilink.config.yaml --clave capacidad --clave aviso_de_caida --clave autenticacion.indicativo_pais --clave "herramientas[reiniciar_ont].exige_previas" --clave "herramientas[reiniciar_ont].descripcion"` (primero sin `--aplicar` para ver el diff). **No** `cargar_config.py`: el YAML entero apaga la encuesta `solo_a`. `horario_avisos` y `autonomia_ganada` no hace falta cargarlas: sus valores por defecto (7 a 20 h; umbrales por defecto sobre el piso) son los que se quieren | Sin `estados_que_se_avisan` el aviso de caída no arma ninguna lista (`NO_CONFIGURADO`); sin `indicativo_pais` ningún aviso sale a un móvil del ISP (la vista previa de la caída lo dice antes de aprobar); sin la `descripcion` de `reiniciar_ont` el modelo no sabe que tiene que consultar la falla de barrio antes de proponer el reinicio, y la previa nueva lo rechaza. Fallan cerrado |
| 4 | Plantillas en Meta: `visita_programada`, `ticket_creado`, `falla_en_la_red`, `falla_resuelta` (sugeridas en el catálogo) | Crearlas desde Ajustes → WhatsApp → Plantillas y esperar la aprobación | Los avisos quedan apagados o dicen `plantilla_no_aprobada`. Nacen apagados igual: se encienden en Mensajes automáticos, primero en modo prueba |

Y una tarea periódica nueva del CRM, `retomar-avisos-de-caida` (cada 10 min, en `crm/celery.py`): la levanta el beat que ya corre, sin variable nueva. **Nada de esto da autonomía**: una acción solo se hace sola cuando un ADMIN la promueve desde `/capacidad` con la evidencia a la vista.

**Decisión revertida a propósito: la descripción del ticket SÍ se copia, aunque pueda traer PII (10/09/2026).** El importador la excluía, y el motivo está escrito en `importacion_io.py`: *«ese campo es texto libre de un operador y ya se sabe que trae PII embebida (PRD §7.4); lo que se guarda es la referencia para ir a buscarla»*. Ese motivo **sigue siendo cierto**. Se acepta el riesgo igual.

Lo que lo cambió fue mirar la pantalla al lado de la de WispHub: el ticket decía *«Pago reconexión en factura»* y el caso en Dexter no lo tenía, así que quien atendía no sabía por qué el cliente estaba sin servicio y tenía que saltar al otro sistema para enterarse. El contexto operativo pesa más que el riesgo — y es una decisión de producto tomada con el riesgo a la vista, no un descuido.

Con minimización, no a cambio de nada: se copia **solo la descripción**, convertida a texto plano y **acotada a 800 caracteres** (`imp.TOPE_DESCRIPCION`) porque cuanto más texto libre se arrastra, más probabilidad de traer un dato que nadie necesitaba. No se copia el payload crudo del ticket, ni contraseñas, ni coordenadas. Vive en el `description` del Case, con los permisos del Case y el aislamiento por organización de siempre.

**Lo que esto implica y conviene tener presente:** ese texto queda en el CRM, alcanzable por el buscador de la bandeja y por cualquier exportación de casos. Si algún día hay que responder a un derecho de supresión, es un lugar más donde mirar.

**El modelo no ve las imágenes (24/08/2026).** Cuando un cliente manda una foto, el modelo recibe el texto `[El cliente envio una foto]` y nada más (`nucleo/canales/api.py`); los bytes se guardan en `asistente.media` y se conservan 30 días, pero no viajan al modelo. No hay ningún camino de visión en el sistema.

Importa porque el flujo de **cambio de WiFi** lo necesita: cuando el cliente dice que no recuerda su clave actual, se le pide foto de la cédula del titular y el agente tiene que **leer** ese dato para seguir. Hoy no puede. Queda pendiente a propósito, no olvidado.

Lo que hace falta cuando se retome: confirmar si `deepseek-v4-flash` acepta imágenes (si no, hace falta un segundo modelo solo para esto, con su costo y su latencia), y una regla que no se puede saltear — lo que se lea se **compara** contra la cédula del titular en WispHub, nunca se acepta como "parece válida". Una foto de WhatsApp movida o con brillo se lee mal, y equivocarse acá es o bloquear a un cliente legítimo o dejar pasar a un impostor. Si no se puede leer o no coincide: va a una persona, nunca a una suposición.

**`umbral_similitud` — cerrado, no era el número (20/08/2026).** La cifra de 0.35 (y el ejemplo del ajiaco arrastrando 0.350) se midió con el corpus vectorizado en `bge-m3` y las consultas ya vectorizadas con OpenAI — dos espacios vectoriales distintos, comparación sin sentido, no un umbral mal puesto. Re-medido con ambos lados en el mismo modelo (`text-embedding-3-large` recortado a 1024, ver embeddings.py) contra preguntas reales de `asistente.unanswered_queries` más un control deliberadamente ajeno: la ajena cae a 0.174 (margen amplio) y las preguntas de venta reales caen entre 0.40 y 0.48. **0.35 queda como está.**

De paso salió un hallazgo más grande que el umbral: los 18 documentos del corpus tenían `roles_permitidos: [soporte, facturacion, administracion]` — ninguno alcanzable por `cliente_final`, `ventas`, `soporte_tecnico_cliente` ni los otros roles de cara al cliente. Por eso las ~103 preguntas distintas registradas en `unanswered_queries` para esos roles tenían `mejor_similitud` **NULL siempre**, sin excepción: `match_chunks` filtra por rol antes de calcular ninguna similitud, así que devolvía cero filas pase lo que pase con el umbral. Ajustar el número no iba a cambiar nada de lo que recibía un cliente. Primer documento asignado a un rol de cliente: `MANUAL-VENTAS-01` (técnica de ventas, sin precios ni planes — esos siguen calculados por `consultar_planes_venta`), asignado a `ventas`.

**Modelo documental: lo que se decidió NO hacer todavía (22/08/2026).** Al agregar la aprobación de documentos y el guardado del archivo original (`supabase/202608231328_aprobacion_documentos` y `supabase/202608231459_original_documentos`) se evaluó un modelo más completo y se dejó afuera a propósito. Queda anotado para cuando aparezca la presión que lo justifique, y con el motivo por el que hoy no se hizo:

- **Tabla `document_versions` separada, con los chunks apuntando a la versión.** Es la forma canónica, pero el eje de versión **ya existe**: `asistente.documents` se indexa por `codigo + version`, así que subir la v02 crea una fila nueva y la v01 queda intacta. Lo que faltaba —que no se pudieran pisar los bytes de una versión ya aprobada— se resolvió con una regla en `ingerir()`. Migrar `document_chunks.document_id` → `document_version_id` obligaría a tocar `match_chunks`, que corre en **cada mensaje de cada cliente**. Hacerlo el día que convivan varias versiones del mismo código, no antes.
- **Separar `approval_status` de `ingestion_status`.** Hoy `estado` mezcla las dos cosas (`pendiente`/`vigente`/`obsoleto`). Conceptualmente son distintas —un documento puede estar aprobado y haber fallado la vectorización— pero hoy la ingesta es síncrona y si falla lanza excepción: ese estado no existe. Vale la pena el día que la ingesta pase a una cola.
- **Dos listas de acceso distintas.** Una cosa es *"¿puede el asistente usar este contenido?"* (los `roles_permitidos` de hoy) y otra *"¿puede esta persona descargar el `.docx` completo, con firmas y anexos?"*. No aplica todavía porque no hay ninguna forma de descargar el original — el día que se agregue ese botón, no reusar la primera lista para la segunda.
- **Mover los bytes a un almacenamiento de objetos.** Hoy van en `bytea` (~20 documentos de 30 KB a 2 MB, y ya existía el precedente de `asistente.media`). Se reconsidera si aparecen miles de documentos, archivos mucho mayores, o el backup de Postgres empieza a molestar. Cuando pase, en la tabla queda la referencia y **la semántica de "esta versión fue aprobada" no cambia**: es lo que hay que preservar en esa migración.

**Limpiar el esquema `asistente` de la base de isp-reports.** Una corrida temprana lo creó ahí con 106 fragmentos, cuando todavía se creía que el asistente viviría dentro de esa base. Está aislado en su propio esquema y no estorba, pero es contaminación de un proyecto en otro. `drop schema asistente cascade` contra `supabase-515b-db` no deja rastro — el esquema se diseñó para eso.

**Cerrar los puertos de Postgres expuestos.** Hoy `5432`, `6543`, `5433` y `6544` escuchan en la IP pública, protegidos solo por contraseña. Una vez que el CRM y el motor corran dentro del servidor, nadie externo los necesita. Para acceso administrativo desde fuera, túnel SSH en vez de puerto abierto:

```
ssh -L 5434:<ip-del-contenedor-db>:5432 root@86.48.18.185
```

**Un rol `crm_user` para Django — creado y verificado (18/08/2026), falta el corte en Dokploy.**

Hoy el CRM se conecta como `postgres`, que tiene `BYPASSRLS` — las políticas de aislamiento no se evalúan. Con una sola organización no hay fuga posible entre clientes, y por eso es fácil de olvidar; el riesgo real es otro, y hay que decirlo primero: **el propio diagnóstico de BottleCRM (`manage_rls --status`) miente en este entorno.** Solo mira `usesuper` en `pg_user` (`common/management/commands/manage_rls.py:60`), y en Supabase `postgres` tiene `rolsuper=false` pero `rolbypassrls=true` — dos atributos distintos que el comando no distingue. Reporta *"Database user postgres is not a superuser — RLS will be enforced"*, y es falso: verificado por SQL directo (`select rolsuper, rolbypassrls from pg_roles`), las 60 tablas de `ORG_SCOPED_TABLES` tienen su política `ENABLED (forced)` — las migraciones de BottleCRM ya las activaron — pero no protegen nada mientras el CRM se conecte como `postgres`. Es exactamente el error que la propia documentación de BottleCRM (`postgresql-and-rls.md`) advierte que puede pasar desapercibido "sin error, sin log", solo que aquí pasa incluso con su propia herramienta de verificación.

**Lo que ya se hizo, sin tocar producción:**

1. `crm_user` creado en la base real (`CREATE ROLE ... LOGIN`, sin `BYPASSRLS`, sin `SUPERUSER`) con `GRANT ALL` sobre el esquema `public` (tablas, secuencias y funciones existentes, más `ALTER DEFAULT PRIVILEGES` para las que cree `postgres` a futuro). El esquema `asistente` del motor **no** se tocó — mismo criterio de aislamiento que ya separa `app_backend`.
2. Verificado con el backend local apuntando a la base real (ver "Desarrollo local contra la base real"), sin pasar por Dokploy: `manage_rls --verify-user` confirma `Is superuser: False` bajo `crm_user` — a diferencia de `--status`, este SÍ pregunta lo correcto. `--test` no corre (pide 2 organizaciones y hoy hay 1), así que se probó a mano: con `app.current_org` puesto al id real, `crm_user` ve exactamente las mismas filas que ve `postgres` sin ninguna restricción (11 `cases`, verificado); sin contexto, 0 filas — el fail-safe funciona.
3. Revisadas las 11 tareas de Celery en `common/tasks.py`: las que tocan tablas con RLS (`remove_users`, `update_team_users`, `purge_read_notifications`, `ingerir_documento_en_asistente`, `retirar_documento_del_asistente`) ya llaman `set_rls_context()`. Las que no lo llaman (`send_welcome_email` y las otras tres de email, `flush_expired_refresh_tokens`) operan sobre `profile`/`user`/tokens, que **no** están en `ORG_SCOPED_TABLES` — no necesitan contexto. No hay ninguna tarea activa en este despliegue que vaya a devolver "cero filas" en silencio tras el corte.

**Lo que falta, y por qué no se hizo solo:**

`docker/backend/entrypoint.sh` corre `migrate --noinput` con las mismas credenciales (`DBUSER`/`DBPASSWORD`) con las que gunicorn sirve las peticiones — no hay un usuario de migración separado. Si `crm_user` se pone en Dokploy, las migraciones **futuras** de BottleCRM correrían como `crm_user`, que no es dueño de las tablas: una migración nueva que llame `get_enable_policy_sql()` sobre una tabla recién creada (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY`) fallaría, porque esa operación exige ser el dueño. No es un problema hoy — no hay ninguna migración pendiente que lo necesite — pero es una decisión de despliegue (¿migrar siempre con una credencial de owner aparte? ¿aceptar el riesgo y arreglarlo si aparece?) que no me correspondía tomar sola.

**Activado en producción (18/08/2026), con un incidente real de por medio — ver abajo.** `DBUSER`/`DBPASSWORD` son una sola variable compartida por todo el stack (Docker Compose, no un panel por servicio como se pensaba al principio), así que el corte fue un solo cambio, no tres. Primer intento falló el build (`error while interpolating services.backend.environment.DBPASSWORD: required variable DBPASSWORD is missing a value`) por escribir `DBUSER:...` con dos puntos en vez de `DBUSER=...` — un `.env` no es YAML. Corregido, redesplegado.

**La verificación que se hizo en ese momento fue incompleta — solo probó el CRM, no el motor.** `https://agent.rapilinksas.co/login` y `https://agent-api.rapilinksas.co/admin/` cargaban normal, sin 500/502, y eso se tomó como "andá". Pero esas dos URLs son Django, que sí funciona con `crm_user`. El **motor** (`nucleo/`, servicio aparte) también leía `${DBUSER}`/`${DBPASSWORD}` — la misma variable — y `crm_user` no tiene ningún privilegio sobre el esquema `asistente`. Nadie lo notó hasta que un script de este mismo día (`cli/reporte_huecos_documentacion.py`, corriendo local contra la base real) dio `psycopg.errors.InsufficientPrivilege: permission denied for schema asistente`.

**Impacto real, mientras esa configuración estuvo activa:** las conversaciones de WhatsApp siguieron respondiendo normal (el historial de una charla vive en memoria del proceso, no en la base, turno a turno — ver el comentario sobre `--workers 1` más abajo), pero cualquier intento de guardar algo en `asistente.*` —mensajes, `tool_calls`, conversaciones nuevas— falló en silencio: varias de esas funciones atrapan la excepción y solo la logean, a propósito, para no tumbarle la respuesta a un cliente por un problema de auditoría. Consecuencia: un hueco de datos en esa ventana, no un corte de servicio. No se puede recuperar lo que no se guardó.

**Mitigación inmediata:** revertir `DBUSER`/`DBPASSWORD` a los valores de `postgres` en Dokploy, redesplegar. Confirmado que la conexión volvió (`cli/reporte_huecos_documentacion.py` corrió limpio contra datos reales).

**Arreglo de fondo: el motor necesita una credencial propia, nunca la misma que Django.** Se creó `motor_user` — mismo patrón que ya usaba `postgres` para el motor (`LOGIN`, `BYPASSRLS` porque `nucleo/persistencia/db.py::_organizacion()` resuelve el tenant *antes* de bajar a `app_backend`, a propósito, y esa consulta puntual necesita bypass — está comentado así en el propio código), con `GRANT app_backend TO motor_user`. `docker-compose.prod.yml` deja de compartir variable: `motor` ahora lee `${MOTOR_DBUSER}`/`${MOTOR_DBPASSWORD}`, distintas de `${DBUSER}`/`${DBPASSWORD}` que siguen siendo de `crm_user` para `backend`/`celery-*`.

**Para terminar de activarlo en producción**, además de lo ya cargado:

| Servicio | `DBUSER` | `DBPASSWORD` |
|---|---|---|
| `backend`, `celery-worker`, `celery-beat` | `crm_user.05b5a4b4-3b9a-4901-86f2-f3ed8f8ac0a1` | (la de `crm_user`, ya cargada) |
| `motor` | `${MOTOR_DBUSER}` → agregar en Dokploy: `motor_user.05b5a4b4-3b9a-4901-86f2-f3ed8f8ac0a1` | `${MOTOR_DBPASSWORD}` → agregar (entregada aparte, nunca commiteada) |

Redesplegar, y esta vez **verificar el motor específicamente** (no alcanza con que el CRM cargue) — `cli/reporte_huecos_documentacion.py` o cualquier script de `cli/` corriendo contra la base real sirve de prueba.

Sigue en pie el pendiente de fondo del lado de Django: el día que una migración de BottleCRM necesite activar RLS en una tabla nueva, va a fallar bajo `crm_user` porque no es dueño de las tablas (`postgres` sí). No es una tarea de hoy — se resuelve separando la credencial de migración de la de tráfico normal cuando haga falta.

### Credencial de migraciones — el mecanismo ya está, los roles no (16/09/2026)

Ese pendiente dejó de ser hipotético: la migración que lo dispara ya está escrita (`operaciones/0002_rls_operaciones`, y la que falta para las 11 tablas sin RLS). Medido contra PostgreSQL 17 en una base desechable: con las tablas en manos de `postgres` y `migrate` corriendo como `crm_user`, falla con `must be owner of table` **a mitad de la migración**, no al arrancar.

**Lo que ya está en el repositorio** (no toca producción, no crea ningún rol):

`docker/backend/entrypoint.sh` corre `migrate` con `MIGRATOR_DBUSER`/`MIGRATOR_DBPASSWORD` si están definidas, y con `DBUSER` si no. El override es **por proceso**, no un `export`: gunicorn sigue levantando con la credencial de tráfico. Esa distinción importa — servir peticiones como `crm_migrator` sería servirlas como dueño de las tablas, y un dueño se saltea su propia política de RLS salvo que esté `FORCE`.

Antes de cada paso corre `manage.py verificar_credenciales` (`common/credenciales.py`), que falla cerrado ante siete configuraciones incorrectas. Dos merecen mención:

- **El rol se compara sin el sufijo del pooler.** En producción `DBUSER` es `postgres.05b5a4b4-…`, no `postgres`; una guarda que comparara la cadena completa nunca coincidiría y quedaría en verde sin comprobar nada.
- **Que una credencial sirva para migrar no se decide por su nombre.** Se cuenta cuántas tablas de `public` tienen un dueño que el rol efectivo no puede ejercer. Da igual cómo se llame: vale para `crm_user` dueño en desarrollo, para `postgres` en producción y para `crm_migrator` actuando como `crm_owner`. Decidirlo por el nombre habría roto el compose de desarrollo, donde `crm_user` **sí** es dueño de todo el esquema (`docker/postgres/init-rls-user.sql`).

**Qué falta, y es una decisión, no una tarea:** crear `crm_owner` (sin LOGIN) y `crm_migrator` en la base, transferir la propiedad de las 129 tablas, y cargar `MIGRATOR_DBUSER`/`MIGRATOR_DBPASSWORD` en Dokploy. Sin eso, el entrypoint se comporta exactamente como antes — por eso estas variables son opcionales y desplegarlas no cambia nada.

**Verificar el rol efectivo** (no la variable, que es otra cosa):

```
docker compose exec backend python manage.py verificar_credenciales --proposito trafico --con-base
docker compose exec backend sh -c 'echo $DBUSER'
```

**Rollback:** vaciar `MIGRATOR_DBUSER` y redesplegar. El entrypoint vuelve a migrar con `DBUSER`.

**Lección de esto, para cualquier corte de credencial futuro: verificar CADA servicio que lea la variable que se está cambiando, no el primero que responda bien.** Un `grep` de la variable en el compose antes de cortar hubiera mostrado los cuatro servicios que la usaban, no solo los tres que se pensaban cambiar.

**El webhook de WhatsApp — falta el dominio, no el código.** Las rutas ya existen (`GET`/`POST /canales/whatsapp/<tenant>`, ver §4.c) y sus guardas pasan (`py -3.13 tests/test_canal_whatsapp.py`). Lo que falta para el piloto: el DNS de `motor.rapilinksas.co`, crear el dominio en Dokploy con el `PathPrefix`, cargar las variables del §4.c, y cargar los secretos de Meta desde **Ajustes → WhatsApp**. Lo único de producto que sigue dependiendo de terceros son las plantillas para avisos proactivos, que las aprueba Meta.

**Contestarle a un BSUID va por `recipient`, no por `to`.** Está resuelto, pero queda escrito porque el error costó días y no da ninguna señal de que se está cometiendo.

Desde abril de 2026 Meta entrega `contacts[0].user_id` y `messages[0].from_user_id` con la forma `CO.1360399936298471` —un **BSUID** (Business-Scoped User ID)— en vez de `wa_id`/`from`, cuando la persona escondió su número detrás de un nombre de usuario. Los envíos a BSUID se habilitaron en julio de 2026.

El campo del destinatario **no es el mismo para los dos**: `to` es para un teléfono, `recipient` para un BSUID (con `recipient_type: individual` en ambos). Lo resuelve `_destinatario()` en `nucleo/canales/whatsapp.py`.

**Por qué no se ve el error.** Un BSUID mandado por `to` no da 400. Meta acepta con **200**, le extrae los dígitos, los trata como teléfono, y el fallo llega minutos después y por otro lado: un **131026** (*"el número no es un número de WhatsApp"*) en el webhook de `statuses`. El log dice que el mensaje salió. Nada apunta al campo.

Eso mandó la búsqueda a todos lados menos al lugar correcto: se revisó y descartó la URL del callback, `active: true`, la suscripción al campo `messages`, el App Secret, el verify token, el número (`CONNECTED`, `CLOUD_API`, `VERIFIED`), la suscripción de la WABA y la app publicada. Se probaron cinco formas del destinatario en `v23.0` y `v26.0` —**todas usando `to`**, que era el error—. Y se llegó a escribir acá que no había forma de responder, que era falso.

**Dos detalles que hacen fallar la petición:** el `CO.` es parte del identificador, no un prefijo de país — quitarle el punto o los caracteres alfanuméricos la rompe. Y los BSUID están acotados al *business portfolio*: solo un número del mismo portfolio puede escribirle a un BSUID dado.

**Lo que sigue sin poder hacerse** es reconocer al cliente: un BSUID no es un teléfono, así que no cruza contra WispHub. Esa persona tiene que identificarse con la cédula, como cualquier número desconocido. Por eso `mensajes_entrantes()` guarda `telefono` y `bsuid` en campos separados en vez de colapsarlos.

**Autenticar `/chat` y `/agentes` en el motor — COMPLETO (agosto 2026).** Hoy `/chat`, `/agentes` y el resto de rutas internas no pedían nada: lo único que las separaba de internet era el `PathPrefix` de una regla de Traefik, una sola capa, cuando el resto del proyecto usa dos por principio (PRD §7.4). El lado del **motor**: `nucleo/canales/api.py::_exigir_token_de_servicio()` rechaza con 401 cualquier ruta que no sea `/salud` o el webhook de WhatsApp (esas dos se autentican con otro mecanismo — healthcheck sin credenciales y firma de Meta, respectivamente) si no llega el header `X-Servicio-Token` con el valor de `MOTOR_SERVICE_TOKEN`. Guarda: `tests/test_token_servicio.py`.

**Deliberadamente NO bloquea nada si `MOTOR_SERVICE_TOKEN` no está en el entorno** — así no rompe un arranque local ni el despliegue actual, que todavía no la tiene cargada.

**El lado del frontend ya está wireado.** `django-crm/frontend` le habla al motor desde 30 archivos (~40 llamadas `fetch()`), sin un cliente HTTP compartido — cada ruta arma la suya, así que se agregó `lib/server/v2/motor-headers.js` (`headersMotor()`) y se aplicó a las 30. Sin `PRIVATE_MOTOR_SERVICE_TOKEN` puesto, no manda nada (mismo criterio permisivo del motor). **Verificado con el stack local corriendo (Docker), no solo con `pnpm check`**: se activó `MOTOR_SERVICE_TOKEN` en el `.env` local, se confirmó `401` sin header / `200` con el header correcto contra el motor real, y se repitió exactamente la lógica de `headersMotor()` desde dentro del contenedor del frontend contra el motor real — `200`, datos reales. La llamada frontend→motor es una red interna de Docker (`http://motor:5000`) idéntica en forma en desarrollo y en producción (confirmado comparando ambos `docker-compose*.yml`), así que este mecanismo verificado en local es el mismo que correría en Dokploy.

**Lo que la verificación local NO prueba, y sigue siendo un paso manual:** que la variable quede cargada en Dokploy, con el **mismo valor**, en los dos servicios (`motor` y `frontend`). Es configuración de la interfaz de Dokploy, no código.

### Para activarlo en producción

1. Generar un valor random (ej. `openssl rand -hex 32` o cualquier cadena larga e impredecible — no tiene que ser recordable, es una contraseña entre dos servicios).
2. En Dokploy, panel del servicio **`crm`** → **Environment**: agregar `MOTOR_SERVICE_TOKEN=<el mismo valor>` una sola vez (Compose ya lo reparte a `motor` como `MOTOR_SERVICE_TOKEN` y a `frontend` como `PRIVATE_MOTOR_SERVICE_TOKEN`, ver `docker-compose.prod.yml`).
3. **Reload** (o redeploy) para que los contenedores relean el entorno.
4. Confirmar en los logs de `motor` que dice `MOTOR_SERVICE_TOKEN activo` (no `no esta configurado`).
5. Probar `/agentes` y un par de pantallas más — si algo devuelve "Asistente no configurado" o un error de red, revisar que el valor haya llegado igual a los dos servicios.

**El reloj de tareas periódicas nunca corrió — servicio `motor-reloj`, construido y APAGADO (10/09/2026).** Cerrar conversaciones vencidas (`operativo.cerrar_vencidas`) e importar tickets del ISP (`importacion_io.barrido`) colgaban de un `threading.Thread` que arrancaba desde el bloque `__main__` de `nucleo/canales/api.py`. Producción levanta el motor con **gunicorn**, que *importa* ese módulo en vez de ejecutarlo, así que ese bloque no pasa nunca y el hilo no se creó ni una vez.

No es una regresión: gunicorn se adoptó el 10/08/2026 (`b5f4311`) y `cerrar_vencidas` se escribió el 28/08/2026 (`b387613`), dieciocho días después, contra una topología que ya había cambiado. **No hubo excepción, ni log, ni alerta.** El único síntoma era que nada se cerraba solo, que es indistinguible de "todavía no venció ninguna". Se descubrió leyendo la primera línea del log del contenedor, no el código — la auditoría previa había leído el compose con un `awk` que cortó el bloque antes del `command`, y reportó lo contrario.

La lógica **se movió**, no se copió: vive en `nucleo/reloj.py` y `api.py` ya no tiene nada que ver con arrancarla. Guarda: `py -3.13 tests/test_reloj.py` (comprueba, entre otras cosas, que no queden dos implementaciones y que gunicorn no sea responsable de ninguna tarea periódica).

**Llega inerte, e inerte no es muerto.** `RELOJ_HABILITADO` por defecto vale `0`: el contenedor levanta, dice en el log por qué no hace nada, **y se queda vivo sin ejecutar ningún job**. Que se quede vivo es la parte que importa — el servicio corre con `restart: unless-stopped`, así que un proceso que imprime "no habilitado" y *sale*, aunque salga en 0, lo reinicia Docker en el acto, y otra vez, y otra: un contenedor rebotando con cara de servicio apagado. Guarda: `tests/test_reloj.py` levanta el daemon de verdad y comprueba que **no termina**.

Tampoco relee la variable mientras corre, a propósito: el entorno de un proceso ya arrancado no cambia solo. Cambiarla en Dokploy reinicia el servicio, y ese arranque nuevo es el que la lee. Un chequeo periódico prometería una capacidad que no existe.

El interruptor vive en el entorno del servicio y **no** en `tenant_config`, porque la config del tenant dice *qué* hacer y con qué reglas; si este proceso debe estar corriendo es una decisión de operación.

**Las credenciales no viajan por el compose — viajan por la base.** `motor` y `motor-reloj` son contenedores distintos, así que una credencial cargada en uno no existe en el otro salvo que viaje por algún lado. `secretos.obtener` mira primero `asistente.tenant_secrets` (cifrado, por empresa, editable desde **Ajustes → Credenciales**) y solo después el entorno, así que alcanza con que el reloj tenga `SECRETOS_CLAVE_MAESTRA`.

Medido el 10/09/2026 contra producción: las tres credenciales que el reloj va a necesitar —`IMPORTACION_API_TOKEN` (las cuatro herramientas internas de Fase 2), `WISPHUB_API_KEY` (responder/cerrar ticket) y `BOTTLECRM_API_TOKEN` (cerrar caso)— están en `tenant_secrets` de rapilink y **resuelven**. Las dos primeras se comprobaron desde un proceso que no las tiene en su entorno, así que la resolución por base está probada, no supuesta.

Por eso `IMPORTACION_API_TOKEN` **no** se declara en el `environment` de `motor-reloj`: sería un segundo lugar de edición para el mismo secreto y, como la base gana, la copia del compose quedaría vieja sin que nadie lo note. `tests/test_reloj.py` deduce del catálogo del tenant qué `auth_ref` va a necesitar el reloj (no de una lista escrita a mano) y exige que el servicio declare `SECRETOS_CLAVE_MAESTRA`; `--once --dry-run` reporta por tenant si cada una resuelve, sin exponer ningún valor.

**El ciclo hace tres cosas, en este orden, y cada una aislada.** Por tenant: (A) cerrar conversaciones vencidas, (B) descubrir e importar tickets, (C) reconciliar los `external_*` de los casos que ya existen. A la corre el reloj; B y C viven las dos dentro de `importacion_io.barrido()`.

C se cableó el 10/09/2026, **después** de auditar el primer ciclo automático real: creó los 3 casos esperados y reconcilió **cero**. La reconciliación estaba construida, probada y sin nadie que la llamara — `aplicar_reconciliacion` solo se alcanzaba desde el CLI. Es el mismo bug que el reloj muerto, en chico. Guarda: `tests/test_reloj.py` corre el `barrido` de verdad entrando por el reloj y exige que la reconciliación se ejecute en el ciclo.

Aislamientos, los cuatro medidos: una importación rota no impide reconciliar (el paso B entero va en su `try`, no solo el listado); una reconciliación rota no revierte lo importado ni corta al tenant siguiente; ninguna de las dos mata los vencimientos; ninguna mata el proceso. Y los contadores van **separados** — `importacion: {inspeccionados, candidatos, creados, ya_estaban, fallidos}` y `reconciliacion: {alcanzados, con_diferencia, actualizados, sin_cambios, fallidos, errores_lectura}` — sin ningún número plano arriba que los sume, que es el que se lee mal justo cuando algo anda mal.

**`cada_horas` manda sobre el subsistema entero.** En 0 no se importa **ni se reconcilia**. Es la única semántica explicable en una frase; la alternativa dejaba un estado incómodo ("no importa nada pero igual habla con el proveedor cada hora") y un segundo interruptor que recordar. Si algún día hace falta refrescar sin importar, eso es una clave nueva y explícita en la config, no una excepción escondida en el código.

**Una sola réplica, y es una condición.** `cerrar_vencidas` es idempotente entre pasadas sucesivas (`conversaciones_sin_respuesta` filtra por `estado <> 'cerrada'`), pero **no** ante dos ejecuciones simultáneas: dos procesos leen la misma lista antes de que ninguno escriba, y los dos responden y cierran el ticket del proveedor — el texto de cierre queda dos veces en su histórico. (Al cliente no le llega dos veces: `cerrar_todo` no manda nada por el canal.) La importación sí es idempotente, por `UNIQUE(org, provider, external_ticket_id)`. Antes de escalar este servicio hay que resolver lo primero.

**Deuda anotada: `SystemExit` como error de configuración recuperable.** Los límites por tenant/tarea del reloj capturan `(Exception, SystemExit)`, y no por precaución genérica: hay **7 `raise SystemExit`** en su propia cadena de llamadas (5 en `importacion_io.py`, 2 en `conexion.py::dsn`). En un CLI eso está bien — el programa termina y lo explica. Dentro del reloj mataría el proceso, y un solo tenant mal configurado se llevaría puestos a los demás. La captura es correcta *ahí*; lo que está mal es el origen: infraestructura que señala configuración faltante debería levantar una excepción de dominio, no pedir la salida del proceso. No se refactoriza ahora para no ampliar el cambio. `KeyboardInterrupt` sigue propagándose: parar el proceso tiene que poder pararlo.

**Qué tenants recorre, y cómo los descubre.** Desde el 31/10/2026, las filas de `asistente.tenant_config` con `activo` y una config cargada (`db.tenants_activos`; la columna nace con `'{}'`, y una fila así es una empresa que nadie cargó todavía). Antes listaba los `tenants/*.config.yaml` de la imagen: una empresa dada de alta solo en la base era **invisible** para el reloj y el reconciliador hasta un commit y un redespliegue, y una dada de baja seguía recibiendo trabajos. **Sin base no atiende a nadie**: no cae al YAML, y lo dice en el log (`no se pudo listar las empresas`). Para comprobarlo después de un despliegue, dentro del contenedor `motor-reloj`: `RELOJ_HABILITADO=1 python -m nucleo.reloj --once --dry-run`, y la línea `ciclo inicio` tiene que nombrar a `rapilink`. Si sale vacía con la base arriba, el usuario del reloj no puede leer `tenant_config.activo`. Prueba: `tests/test_reloj_empresas_desde_la_base.py`. *Medido tras el despliegue del 31/10/2026 (comprobado el 01/11):* la línea nombró a `rapilink` y además a cuatro `prueba-b4-*` / `prueba-entrega-*`, que dejaron pruebas cortadas contra producción el 06/10 (organización, fila de config vacía, 26 conversaciones). El reloj las salteaba con un error por vuelta. Desde entonces el listado exige config cargada, y las 33 pruebas que siembran empresas se niegan a correr contra una base que no sea local (`tests/base_local.py`, guarda `tests/test_base_local.py`).

### Para activarlo en producción

Son dos interruptores independientes y conviene mirarlos por separado: el del **proceso** (este) y el de **cada trabajo** (la config del tenant). Encender el proceso con los trabajos en 0 no importa nada ni cierra nada — es exactamente el estado en que conviene verlo correr la primera vez.

1. Desplegar. El servicio aparece como un contenedor más (`crm-agentico-*-motor-reloj-*`), o sea uno más de los que lista §6.
2. En el log de arranque tienen que estar las tres líneas, sin secretos:

   ```
   [reloj] motor-reloj iniciado
   [reloj] RELOJ_HABILITADO=0
   [reloj] scheduler inerte: no se ejecuta ningun job. ...
   ```

   Y el contenedor tiene que quedar **Running estable**: `docker ps` con uptime creciendo y *restart count* quieto. Si rebota, parar acá.
3. Smoke sin encender nada, desde su propio contenedor:

   ```
   docker exec <motor-reloj> env RELOJ_HABILITADO=1 python -m nucleo.reloj --once --dry-run
   ```

   El `env` afecta solo a ese proceso: no toca lo que Dokploy tiene guardado ni al daemon, que sigue inerte. Usa exactamente la misma implementación. Reporta, por tenant, credenciales que resuelven, plazo y candidatas de vencidas, `cada_horas`, proveedor, y qué haría una pasada ahora. Cero efectos.
4. Recién entonces, en Dokploy, panel del servicio **`crm`** → **Environment**: `RELOJ_HABILITADO=1`. **Reload**.
5. En el log tiene que aparecer `[reloj] scheduler activo ciclo_min=60 primera_en_min=5 tenants=N`, y **cinco minutos después** el ciclo completo (`ciclo inicio` → una línea por tenant → `ciclo fin ... proximo en ~60 min`); de ahí en más, uno por hora. La primera pasada no es inmediata: el proceso duerme primero, a propósito. Hasta el 19/10/2026 esa primera espera era de 60 min, y como **cada deploy reinicia el reloj**, con deploys casi cada hora la importación no llegaba a correr (ese día, 22 tickets aceptados seguían sin crearse; ver `RETRASO_PRIMERA_VUELTA_SEGUNDOS` en `nucleo/reloj.py`).
   - Si faltan tickets de WispHub en Dexter, se mide sin escribir con `python cli/importar_tickets.py <tenant> --dry-run --dias 5` en el contenedor `motor-reloj`: la línea `[areas]` y el bloque `por resultado`. `SIN_RESPONSABLE_DISPONIBLE` significa que **nadie tiene el área destino** (el área de una persona se pone en *Equipo y acceso*, no en *Agentes*). Con `--aplicar` crea los candidatos.
   - La reconciliación relee como mucho `importacion_tickets.reconciliar_por_vuelta` casos por vuelta (200 por defecto), los de lectura más vieja primero; los que fallan siempre usan como mucho la mitad del cupo. Antes releía todos: ~800 consultas y más de 50 min por vuelta. El CLI `--solo-reconciliar` relee **todos**, sin tope.
   - **Límites conocidos** (auditoría del 19/10/2026, no resueltos):
     - **No correr `python -m nucleo.reloj --once` real en los ~10 min siguientes a un deploy.** La vuelta del daemon arranca a los 5 min y no hay candado: las dos corren a la vez, y `cerrar_vencidas` no es idempotente ante eso (el texto de cierre quedaría dos veces en el ticket de WispHub). Para importar a mano, el CLI `importar_tickets.py --aplicar`, que solo importa.
     - **El avance de la reconciliación es todo o nada por vuelta:** lee los N casos y recién después escribe. Un deploy durante la lectura (unos minutos) pierde esa vuelta entera.
     - **`cada_horas` vive en memoria:** tras cada reinicio el barrido corre a los 5 min aunque el tenant tenga `cada_horas` mayor a 1.
     - **Un campo nuevo de la config bloquea el rollback** si alguien edita la config después del deploy: el editor lo deja escrito en la base y el código anterior lo rechaza (`extra="forbid"`). Vale para `reconciliar_por_vuelta` y para cualquier campo nuevo.
6. Con `importacion_tickets.cada_horas` en 0 (el valor de hoy) la línea del tenant dice `'importacion': {'le_toca': False, 'cada_horas': 0, 'haria': 'nada: ...'}`. Eso es lo correcto: encender el reloj **no** enciende la importación.

Para forzar una pasada de verdad sin esperar la hora: `docker exec <motor-reloj> python -m nucleo.reloj --once`. Respeta `RELOJ_HABILITADO`: apagado, sale sin hacer nada.

`--dry-run` no tiene reglas propias — consulta la **misma** query que usa `cerrar_vencidas` para elegir a quién cerrar y llama al barrido con `aplicar_cambios=False`, así que no hay un segundo motor de reglas que pueda discrepar del real.

**Deuda: `editor._editar` reescribe defaults ausentes (10/09/2026).** Una mutación de UNA clave (`importacion_tickets.cada_horas: 0 → 1`) produjo un documento con **68** hojas distintas. Las otras 67 fueron `herramientas[0..66].consulta_guias_tv: <no estaba> → false`: el campo entró al schema ese mismo día (`0fa503a`) con default `False`, y `_editar` valida y **reserializa el documento entero** por Pydantic, así que todo campo nuevo se materializa con su default en cada objeto aunque nadie lo pida.

Fue semánticamente neutro —ninguna herramienta lo tenía, ninguna quedó en `true`, y se verificó una por una que las 67 no cambiaron en ningún otro campo— y por eso la v138 **no se revirtió**. Importa igual por dos razones: el diff de una edición mínima deja de ser legible (auditar "qué cambió" pasa a ser buscar una aguja entre 67 líneas de ruido), y un default nuevo se aplica retroactivamente sin que nadie lo decida.

Qué evaluar cuando se retome: `model_dump(exclude_unset=True)` en el camino de escritura, o —probablemente lo correcto— aplicar la mutación como **patch sobre el documento original** y usar el modelo solo para *validar* el resultado, no para producir lo que se guarda. Con una prueba que edite una sola clave y exija exactamente una hoja distinta en el diff.

**Dar de alta un segundo ISP** — *lo que sigue es historia del 24/09/2026; el pegamento ya está*: el frontend saca la empresa de la sesión desde el 06/10 y el backend de la organización desde el 31/10/2026 (PRD §8.17, Ola 1), y el compose no declara ninguna variable de empresa. **Lo que quedaba** era lo de abajo, y se resolvió el 31/10/2026: el reloj descubre las empresas en la base (§ del reloj), el dominio del webhook es un dato de la instalación con su mudanza escrita en §4.d, y `--workers 1` se queda, con su motivo (abajo).

**El motor está listo, el pegamento no** (24/09/2026). El motor ya es multi-empresa de verdad —la URL del webhook lleva el tenant (`/canales/whatsapp/<slug>`), las credenciales van cifradas por empresa en `asistente.tenant_secrets`, y el aislamiento está medido: `app_backend` sin fijar empresa ve **0 filas**, no todas—. BottleCRM, por su lado, ya es multi-organización.

Lo que no acompaña es lo que los une: **`PRIVATE_ASISTENTE_TENANT` es una variable de entorno usada en el frontend, y nunca se deriva de la organización del usuario logueado**.

⚠️ **Y la deuda crece.** Cuando esto se escribió eran **23 lugares**; medido el 24/09/2026 son **70 archivos y 80 apariciones**, y **ninguna** deriva el tenant de `locals.org`. Se triplicó mientras el camino seguía sin decidirse. Cada pantalla nueva del asistente suma una más, así que el costo de la opción «una plataforma» sube solo con el tiempo — que es justamente el argumento para decidir antes y no después. Con una sola empresa no se nota; con dos, hay que elegir:

| Camino | Qué implica | Costo |
|---|---|---|
| Un despliegue por ISP | Cada uno con su CRM y su frontend | Cero código, más contenedores que mantener |
| Una plataforma, N ISPs | Que esos 23 lugares saquen el tenant de `locals.org` | Trabajo acotado y mecánico, toca todas las pantallas del asistente |

Es una decisión de producto —¿se vende una instalación por ISP, o una plataforma donde entran varios?— y conviene tomarla **antes** de escribir el código, no después.

Dos cosas que se deciden junto con eso:

- **El nombre del dominio del webhook.** `motor.rapilinksas.co` está bajo la marca del primer cliente; el segundo ISP estaría pegando el dominio de otra empresa en su configuración de Meta. Si el camino es "una plataforma", conviene un dominio neutro desde el principio: cambiarlo después obliga a que **cada** cliente reconfigure su webhook en Meta a mano. *Decidido el 31/10/2026: el dominio pasa a ser de Dexter al salir a producción; los pasos están en §4.d.*
- **El motor corre con `--workers 1`** (ver el comentario en `docker-compose.prod.yml`). No es por memoria: `_sesiones` guarda el historial caliente en RAM del proceso. *Decidido el 31/10/2026 (PRD §8.17): se queda en un proceso.* Un turno pasa casi todo su tiempo esperando al modelo y a WispHub, y esa espera la absorben los hilos. Varios procesos no agregan capacidad y obligan a mover a la base el candado por conversación, el cupo por empresa y la coherencia del historial. Lo que sí se arregló es lo que ese proceso único perdía en cada despliegue: el SIGTERM mataba los turnos en vuelo y el mensaje se perdía sin rastro (medido). Ahora gunicorn los espera —hasta 35 s, o lo que quede hasta los 40 desde el SIGTERM— y nombra en el log al que tuvo que cortar (`nucleo/canales/en_vuelo.py`, `nucleo/canales/gunicorn_conf.py`). En el log del motor, al apagar: `apagado: esperando turnos en vuelo` y después `todos los turnos en vuelo terminaron` o `turnos cortados sin terminar` con sus huellas. Si aparece la primera sin ninguna de las otras dos, el proceso murió antes de escribir el resumen.

**El 502 de `crm.rapilinksas.co` — ya no pasa (medido el 15/09/2026).** Ese dominio devolvía 502; hoy responde el Studio a través de Kong (`401` con basic-auth, ver §4.b). Lo que queda pendiente sobre ese dominio es otra cosa: que no publique más de lo necesario (§4.b.1).

**Variables muertas en `.env` — retiradas (18/08/2026).** `VITE_SUPABASE_URL` y `VITE_SUPABASE_ANON_KEY` no las usaba nadie en este repositorio (confirmado por grep completo, no solo por sospecha) — residuo de un diseño anterior donde el frontend hablaba directo con Supabase; ARQUITECTURA.md también las listaba y quedó corregido. Solo en el `.env` local, no versionado — cada colaborador con su propia copia debe quitarlas a mano si las tiene.

## Diagnóstico

Errores que ya costaron tiempo una vez.

**`permission denied for schema asistente` (o `for table migraciones_aplicadas`) al correr `cli/migrar_asistente.py`.** No falta un usuario ni hay que pedir credenciales nuevas: el migrador eligió la credencial equivocada. Medido el 29/10/2026, solo lectura, contra producción. En el `.env` de desarrollo conviven tres credenciales de base, y **solo una sirve para el ledger del motor**:

| Variable | Rol | Para qué es | `--estado` del ledger del motor |
|---|---|---|---|
| `MIGRATOR_DBUSER` | `crm_migrator` | las migraciones de **Django** (el `entrypoint.sh` del backend) | `permission denied for schema asistente` |
| `MOTOR_DBUSER` | `motor_user` | el **tráfico** del motor (lo lee `docker-compose.prod.yml` como `DBUSER` del servicio `motor`) | `permission denied for table migraciones_aplicadas` |
| `DBUSER` | `postgres` | la que aplicó las migraciones del motor hasta hoy | responde: 68 aplicadas, 3 pendientes |

El migrador toma `MIGRATOR_DBUSER` si existe y `DBUSER` si no (`cli/migrar_asistente.py::credencial`, desde `7920c201`, 08/10/2026). Esa precedencia se pensó para el contenedor del motor, donde `DBUSER` es `motor_user`; en una máquina con el `.env` completo elige la del CRM, que no tiene nada sobre `asistente`. El comando no lee el `.env` por su cuenta: usa lo que haya en el entorno del proceso. Para correrlo con la credencial correcta, vaciar el override **solo para ese comando** (no se edita el `.env`):

```
# PowerShell
$env:MIGRATOR_DBUSER=''; $env:MIGRATOR_DBPASSWORD=''; py -3.13 cli/migrar_asistente.py --estado
# Git Bash
MIGRATOR_DBUSER= MIGRATOR_DBPASSWORD= py -3.13 cli/migrar_asistente.py --estado
```

En PowerShell, `$env:X=''` **borra** la variable en vez de dejarla vacía: si después algo carga el `.env` completando lo que falta (un `dotenv` sin `override`), la vuelve a poner y el migrador se conecta otra vez como el CRM. Pasó así el mismo 29/10. En ese caso el override tiene que ir **después** de cargar el `.env`, en el propio proceso (`os.environ.pop("MIGRATOR_DBUSER")`). La primera línea que imprime dice con cuál se conectó (`[migrar] conectando con la credencial de DBUSER`): si dice `MIGRATOR_DBUSER`, el override no tomó. Así quedaron sin aplicar, creyendo que faltaba una credencial, `202610281600_encuestas_whatsapp` y `202610290900_mensajes_automaticos`; y `202610081900_roles_scheduler_a_motor` lleva pendiente desde el 08/10 con un diagnóstico escrito en su propia cabecera que solo miró `motor_user` y `crm_migrator`. Que `DBUSER` lea el ledger está medido; que pueda además **conceder** los roles del scheduler (hace falta `ADMIN` sobre ellos) no, hasta correr `--aplicar`.

**La plataforma «cierra la sesión sola» después de un rato (típicamente al cumplirse la hora).** Hasta el 11/11/2026 no era el refresh token venciendo sino el frontend borrando las cookies por una carrera en la rotación del token, o por tratar una demora del backend como un rechazo (PRD §8.22). Desde entonces solo un rechazo explícito del backend cierra la sesión, y queda registrado. Antes de culpar a las credenciales, mirar el log del contenedor del frontend:

```
docker logs <frontend> 2>&1 | grep -E "sesion_refresh_rechazado|Token refresh failed"
```

Un `sesion_refresh_rechazado` con `status: 401` justo antes del cierre es el backend diciendo que ese refresh ya no vale (vencido a los catorce días, o retirado por un cierre de sesión en otra pestaña). `Token refresh failed:` con `ECONNABORTED` o `ECONNREFUSED` es el backend sin contestar: el pedido respondió 503 y la sesión siguió, así que si aun así se cerró, el problema es otro. Si no hay ninguna de las dos líneas y la sesión igual se cerró, el borrado no vino de `sesion.js`: buscar quién más escribe `jwt_refresh` (`grep -rn "jwt_refresh" django-crm/frontend/src`).

**`fetch failed` (o `Bad Gateway`) en mitad de una conversación que venía bien, y la respuesta SÍ está guardada en la base.** No es el motor caído: es el motor tardando de más *después* de haber hecho su trabajo. `atender_turno()` (`nucleo/canales/api.py`) calcula la respuesta, la persiste, y **recién después** — todavía dentro del mismo request, antes de devolver el HTTP — hace hasta tres llamadas más al modelo que no son parte de la respuesta del cliente: evaluar si corresponde escalar, verificar agendamiento, y auditar con el supervisor. Si alguna se demora, el proxy corta la conexión y el cliente ve un error por una respuesta que ya existía.

La señal que lo identifica, y que evita perseguirlo como un problema de red: **buscar la conversación en `asistente.messages` y ver si la respuesta del asistente está ahí.** Si está (y `tool_calls` muestra todo en orden y rápido), el motor funcionó — lo que falló fue la entrega, y la causa está en lo que corre *después* de persistir.

Arreglado el 21/08/2026 acotando cada llamada al modelo: hasta entonces **ninguna** llevaba timeout y se usaba el default del SDK de cada proveedor (minutos, o ninguno). Ahora `nucleo/modelo/cliente.py` define `TIMEOUT_POR_DEFECTO` (90 s, la respuesta que el cliente espera) y `TIMEOUT_SECUNDARIO` (20 s, el trabajo que no espera nadie); los tres llamadores secundarios usan el corto y, si se agota, abandonan esa vuelta y se reintentan en el turno siguiente — que es lo que ya hacían cuando el modelo no contestaba con la función. Guarda: `py -3.13 tests/test_timeouts_modelo.py`.

**El asistente dice que no tiene una herramienta que SÍ está en el YAML.** No es el modelo alucinando: casi seguro está diciendo la verdad sobre la configuración que él ve. El motor lee de `asistente.tenant_config`, no del repo, y redesplegar no la sincroniza. Antes de tocar prompts, comparar:

```
py -3.13 cli/cargar_config.py --ver rapilink
```

Si al rol le faltan herramientas que el YAML sí declara, la cura es `cli/cargar_config.py` (ver §5), no reescribir el prompt. Pasó exactamente así con `confirmar_identidad` en agosto 2026 — ver la advertencia de esa sección.

**Un servicio del compose no resuelve el nombre de otro** (`Temporary failure in name resolution`). Se quedó sin la red `default`, que es por la que los servicios se encuentran por nombre. Pasó con el motor: quedó solo en `dokploy-network` y dejó de ver a `ollama` (el servicio que vectorizaba el corpus antes de pasar a la API de OpenAI, agosto 2026 — ya no existe, pero la lección de red vale igual para cualquier servicio futuro), así que el RAG se apagó. No rompía el turno —`recuperar()` atrapa el error a propósito, porque peor es no atender— así que el asistente siguió contestando, solo que sin la documentación interna, y se notó días después.

Lo que más costó fue el mensaje: la librería de Ollama decía `Failed to connect to Ollama. Please check that Ollama is downloaded, running and accessible`, o sea mandaba a instalar algo que llevaba dos días corriendo, sano y con `bge-m3` bajado. La causa no estaba en Ollama sino en la red.

Se ve en una línea — si dos servicios no comparten ninguna red, ahí está:

```
docker inspect -f '{{.Name}} -> {{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}'   $(docker ps -q --filter name=<servicio-a>) $(docker ps -q --filter name=<servicio-b>)
```

**Por qué se quedó sin `default`, no se sabe.** La explicación obvia —que Dokploy le escribe `networks: [dokploy-network]` al darle dominio, y en Compose declarar una red explícita reemplaza a `default` en vez de sumarse— **no se sostiene**: `backend` también tiene dominio y quedó con las dos. Así que no es una consecuencia automática de tener dominio. Se comprobó el 13/08/2026, después de haberlo escrito acá al revés.

Lo que sí queda resuelto es que no vuelva a depender de eso: los tres servicios con dominio (`backend`, `frontend`, `motor`) declaran **las dos** redes explícitamente en `docker-compose.prod.yml`. Los que no tienen dominio se quedan fuera de `dokploy-network` a propósito: es compartida con los demás proyectos del VPS y ni `redis` ni la base tienen nada que hacer ahí.

**`FATAL: Tenant or user not found`** — No es la contraseña ni el tenant. Casi seguro estás hablando con el pooler **equivocado**: hay dos Supabase en el servidor y durante mucho tiempo solo el viejo publicaba puertos al host. Verifica a cuál llegas antes de tocar credenciales:

```
docker ps --format "{{.Ports}}\t{{.Names}}" | grep supavisor
```

Si el contenedor nuevo muestra `5432/tcp` sin `0.0.0.0:`, no es alcanzable desde fuera y todo lo que llegue a ese puerto lo atiende el viejo.

**`(ECIRCUITBREAKER) failed to retrieve database credentials`** — El cortacircuitos de Supavisor. Tras varios fallos bloquea conexiones nuevas por un rato, **y cada reintento lo mantiene activado**. Deja de reintentar y espera, o reinicia el contenedor del pooler. Es fácil confundirlo con un problema de credenciales y salir a borrar el registro del tenant, que estaba bien.

**`(ENOIDENTIFIER) no tenant identifier provided`** — Falta el sufijo en el usuario. Supavisor exige `postgres.<tenant_id>`, no `postgres` a secas.

**`strconv.ParseUint: parsing "5433:5432": invalid syntax`** — Un mapeo `host:contenedor` puesto bajo `expose:` en vez de `ports:`. `expose:` solo acepta números sueltos y no publica nada; es `ports:` el que publica.

**`external volume "..." not found`** — El compose de desarrollo declara un volumen externo que no existe en esa máquina. `docker volume create <nombre>`.

**La interfaz carga pero ninguna llamada funciona** — CORS. El valor por defecto de `CORS_ALLOWED_ORIGINS` es `http://localhost:5173`, así que sin definirlo el despliegue arranca bien y falla en cada clic. El error en la consola del navegador habla de CORS y no menciona la variable.

**"Correo o contraseña incorrectos" con credenciales correctas** — Ese texto es el **valor por defecto** del frontend (`login/+page.server.js`), no una respuesta del backend: aparece ante cualquier fallo de la petición. La causa real suele estar en los logs del backend. Ya pasó una vez con `DisallowedHost`: el frontend llama a Django por la red interna (`http://backend:8000`), así que las peticiones llegan con `Host: backend:8000` y `ALLOWED_HOSTS` tiene que incluir `backend` además del dominio público. Ante este mensaje, mirar siempre:

```
docker logs <contenedor-backend> --tail 20
```

**El backend no arranca y habla del `SECRET_KEY`** — Con `ENV_TYPE=prod`, Django rechaza cualquier clave que empiece por `django-insecure` y exige mínimo 32 bytes, porque esa clave firma todos los JWT. Es deliberado: falla el despliegue en vez de firmar tokens débiles.

**`Permission denied ... 403` al hacer push** — Credenciales de GitHub, no del repositorio. Suele aparecer después de tocar la instalación de la GitHub App de Dokploy.

**Una acción `default` de formulario llega a una página que no la implementa — cerrado como no reproducible, sin cambio de código.** La petición tenía la firma esperada de una acción SvelteKit (`x-sveltekit-action`), por lo que es consistente con una interacción del cliente de la aplicación y no con un POST HTTP genérico — aunque esa cabecera se puede fabricar, y no hay indicios de que haya pasado.

Sobre el commit `67f5eab` no se encontró ningún camino estático que envíe una acción `default` a una página que no la implemente. El incidente no es reproducible con el código desplegado y no hay una corrección concreta que aplicar. La hipótesis más consistente con la evidencia disponible es una pestaña abierta con una versión anterior del frontend, pero no puede demostrarse retrospectivamente al no existir access log con la ruta.

Si reaparece: registrar ruta, método, timestamp y status en el access log de Traefik permite identificar el origen de inmediato. Sin la URL de la petición, esto se vuelve a quedar en hipótesis.

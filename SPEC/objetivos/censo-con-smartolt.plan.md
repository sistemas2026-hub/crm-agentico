# El censo suma SmartOLT y las direcciones — plan de implementación

> **Para agentes:** SUB-SKILL REQUERIDO: superpowers:subagent-driven-development (recomendado) o superpowers:executing-plans. Los pasos usan `- [ ]`.

**Objetivo:** cada precinto del censo trae dos señales nuevas: el PON (si coincide con el de la caja) y la dirección (si se parece a las de la caja). La caja trae su PON. Ningún veredicto cambia.

**Arquitectura:** el motor (`nucleo/seguimiento/censo_de_caja.py::censar`) ya tiene la ficha de WispHub de cada precinto. Después de decidir los veredictos:
- llama a una herramienta de SmartOLT que se busca **por marca**;
- calcula el PON de la caja por mayoría;
- compara las direcciones en código, en un archivo nuevo.

La plataforma guarda las etiquetas y la similitud, y arma los avisos. La app y la web de la oficina los muestran.

**Tecnología:** Python 3.13 (motor, pydantic), Django + DRF (backend), SvelteKit (web), Flutter (app).

**Diseño:** [censo-con-smartolt.md](censo-con-smartolt.md). Manda sobre este plan.

## Restricciones globales

- **Ningún veredicto cambia.** `clasificar` no se toca, y su salida es idéntica con o sin SmartOLT.
- **Fuera del motor nunca salen una dirección, un nombre ni un `sn_onu`:** ni en la respuesta, ni en el log, ni en la base.
- **SmartOLT caído o sin `sn_onu`** da `sin_dato`, nunca `otro_pon`.
- **Constantes:**
  - `MAXIMO_DE_CONSULTAS_ONU = 24` por censo;
  - el PON de la caja necesita al menos 2 clientes y mayoría estricta;
  - la dirección necesita al menos 3 direcciones en la caja.
- **`umbral_de_direccion`** es opcional y sin valor por defecto. Vacío = no hay aviso de dirección, aunque la similitud se calcula y se guarda igual.
- **`estados_con_onu`** no tiene valor por defecto. Vacía = no se consulta SmartOLT.
- **`nucleo/` no conoce a Rapilink:** `py -3.13 tests/test_nucleo_sin_tenants.py` en verde.
- **Textos al técnico, exactos:**
  - `otro_pon` → «Este precinto figura en otro puerto de la OLT: revisa que esté bien leído.»
  - `no_se_parece` → «La dirección de ese cliente no se parece a las de esta caja: revisa que esté bien leído.»
  - PON de la caja → «Puerto PON de la caja: {olt} · tarjeta {tarjeta} · puerto {puerto}», con « ({caja})» si hay caja.
  - Oficina, precinto `sin_cliente` → «Búscalo en {olt} · tarjeta {tarjeta} · puerto {puerto}: es el cliente de ese puerto que no tiene precinto cargado.»
- **Commits** en español, que digan el efecto, con `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage por rutas explícitas.

## Foco de revisión

Fallas que ninguna prueba de tarea cubre por sí sola. Cada una suma su prueba en la tarea indicada.

1. **Un mismo `sn_onu` en dos precintos** se consulta una sola vez (Tarea 2).
2. **Una respuesta de SmartOLT sin `board` o con `port` vacío** es `sin_dato`, no un PON `("3", "", "")` que coincida con otro igual de roto (Tarea 2).
3. **`umbral_de_direccion = 0`** se acepta y no marca a nadie. **Mayor que 1 o negativo** se rechaza (Tarea 1).
4. **Dirección vacía, `None` o solo signos** no cuenta para el mínimo de 3 (Tarea 2).
5. **Un `pon` o `direccion` desconocido** que mande el motor se guarda como `sin_dato` (Tarea 4).

---

### Tarea 1: Configuración — esquema, editor y la semilla de Rapilink

**Archivos:**
- Modificar: `nucleo/config/schema.py`
  - `ParametrosDeBusquedaPorPrecinto` (~1364);
  - `CensoDeCaja` (~4980);
  - `Herramienta`: marca y validación (~2041, ~2882–2946);
  - la lista de marcas «no son de ningún agente» (~5791).
- Modificar: `nucleo/config/editor.py:1958-1972` (`CENSO_DE_CAJA`, `_mutar_censo_de_caja`)
- Modificar: `nucleo/canales/api.py:6581` (`_censo_json`)
- Modificar: `django-crm/backend/campo/censo_de_caja_views.py:124`: deja pasar las dos claves nuevas.
- Modificar: `tenants/rapilink.config.yaml`
  - herramienta nueva `leer_pon_de_onu`, después de `leer_onu_autorizada`;
  - `campo_sn_onu: sn_onu` y `campo_direccion: direccion` en `buscar_cliente_por_precinto`;
  - `estados_con_onu: [Activo, Suspendido]` en `censo_de_caja`.
- Prueba: `tests/test_censo_de_caja.py`, sección nueva `10.`

**Interfaces que produce:**
- `ParametrosDeBusquedaPorPrecinto.campo_sn_onu: str = ""`, `.campo_direccion: str = ""`
- `class ParametrosDePon(Base)`:
  - `argumento_serial: str`;
  - `campo_olt: str`, `campo_nombre_olt: str = ""`;
  - `campo_tarjeta: str`, `campo_puerto: str`;
  - `campo_caja: str = ""`.
  - Los obligatorios no pueden ir vacíos.
- `Herramienta.lee_pon_de_onu: bool = False`, `Herramienta.parametros_de_pon: ParametrosDePon | None = None`. Van juntos, con GET y `solo_lectura`, con los mismos mensajes que `busca_cliente_por_precinto`. Entra en la lista de marcas que ningún rol puede consultar.
- `CensoDeCaja.estados_con_onu: list[str]`, con el mismo validador que `estados_que_liberan`, y `umbral_de_direccion: float | None = None`, con 0 ≤ u ≤ 1.
- `editor.CENSO_DE_CAJA = ("estados_que_liberan", "cajas_sin_dato", "estados_con_onu", "umbral_de_direccion")`. `_mutar_censo_de_caja` acepta para `umbral_de_direccion` un número o `None`; para los otros tres, lista de textos.
- `_censo_json` suma `estados_con_onu`, `umbral_de_direccion` y `tiene_el_pon` (`censo_de_caja.herramienta_de_pon(config) is not None`, función de la Tarea 2; mientras no exista, se usa `False`).
- La semilla de `leer_pon_de_onu`:
  - `base_url_ref: SMARTOLT_SUBDOMINIO`;
  - `endpoint: /api/onu/get_onu_details/{sn_onu}`;
  - `auth_ref: SMARTOLT_API_KEY`, `auth_esquema: ""`, `auth_header: X-Token`;
  - `extraer_de: onu_details`;
  - `roles_permitidos: [administracion]`, `solo_lectura: true`;
  - `reintentar_identificador_como: {sn_onu: gpon_hex}`;
  - `lee_pon_de_onu: true`;
  - `parametros_de_pon: {argumento_serial: sn_onu, campo_olt: olt_id, campo_nombre_olt: olt_name, campo_tarjeta: board, campo_puerto: port, campo_caja: odb_name}`.

- [ ] **Paso 1: escribir las pruebas que fallan** (sección `10.` en `tests/test_censo_de_caja.py`, con `afirmar`):
  - `CONFIG.censo_de_caja.estados_con_onu == ["Activo", "Suspendido"]` y `umbral_de_direccion is None`;
  - la semilla carga y tiene una herramienta con `lee_pon_de_onu`, con `parametros_de_pon.campo_tarjeta == "board"`;
  - el esquema rechaza `lee_pon_de_onu` sin `parametros_de_pon` («van juntos»), con `metodo: POST` y con `solo_lectura: False`;
  - agregar `leer_pon_de_onu` a `puede_consultar` de un rol da error con su nombre;
  - `CensoDeCaja(umbral_de_direccion=0)` pasa; `1.5` y `-0.1` dan error;
  - `estados_con_onu=["Activo", "activo"]` se rechaza por repetido;
  - `editor._mutar_censo_de_caja(doc, {"umbral_de_direccion": 0.25, "estados_con_onu": ["Activo"]})` deja los dos en `doc["censo_de_caja"]`;
  - `{"umbral_de_direccion": "x"}` da `ErrorEdicion`;
  - `{"otra": 1}` da `ErrorEdicion` con «no se pueden cambiar».
- [ ] **Paso 2:** `py -3.13 tests/test_censo_de_caja.py` → FALLA en la sección 10.
- [ ] **Paso 3:** implementar las interfaces de arriba y la semilla.
- [ ] **Paso 4:** `py -3.13 tests/test_censo_de_caja.py` → `[OK]`, `py -3.13 tests/test_nucleo_sin_tenants.py` → verde, y `py -3.13 tests/test_editor_config.py` → verde.
- [ ] **Paso 5:** commit: «La configuración del censo sabe dónde leer el PON de un cliente y qué estados tienen ONU».

### Tarea 2: El motor calcula el PON de la caja y la señal de cada precinto

**Archivos:**
- Modificar: `nucleo/seguimiento/censo_de_caja.py`
- Prueba: `tests/test_censo_de_caja.py`, sección `11.` El ejecutor falso despacha por `herr.lee_pon_de_onu`: con esa marca devuelve la ONU de un diccionario `ONUS[sn]`, y el serial `"ROMPE_ONU"` lanza una excepción.

**Interfaces:**
- Consume: lo de la Tarea 1.
- Produce:
  - `herramienta_de_pon(config) -> Herramienta | None` (por marca).
  - `censar(...)` suma `"pon_de_la_caja": {"olt": str, "nombre_olt": str, "tarjeta": str, "puerto": str, "caja": str} | None`, y por precinto `"pon": "coincide"|"otro_pon"|"sin_dato"`.
  - Constante `MAXIMO_DE_CONSULTAS_ONU = 24`.

- [ ] **Paso 1: pruebas que fallan.** Fixture: 4 precintos activos en `("3", "1", "3")`, uno activo en `("3", "2", "7")`, uno cancelado y uno activo sin `sn_onu`. Se afirma:
  - `pon_de_la_caja` es `{"olt": "3", "tarjeta": "1", "puerto": "3", ...}`, con `caja` el `odb_name` más repetido;
  - el de `("3", "2", "7")` da `otro_pon`, los cuatro dan `coincide`, y el cancelado y el que no tiene `sn_onu` dan `sin_dato`;
  - **los veredictos son idénticos a los de `veredictos()` con `estados_con_onu=[]`**, precinto por precinto;
  - un precinto con dos clientes, uno `coincide` y otro `otro_pon`, da `otro_pon`;
  - con solo 1 cliente con PON leído → `pon_de_la_caja is None` y todos `sin_dato`;
  - con 2 contra 2 → `None`;
  - `ROMPE_ONU` → ese queda `sin_dato` y los demás siguen;
  - una ONU sin `board` → `sin_dato` (foco 2);
  - el mismo `sn_onu` en dos precintos → una sola llamada (foco 1);
  - 30 activos con `sn_onu` distinto → como máximo 24 llamadas a la herramienta de PON;
  - `estados_con_onu=[]` → cero llamadas y `pon_de_la_caja is None`;
  - en `repr(resultado)` no aparecen ningún `sn_onu` del fixture ni ningún `name` de ONU.
- [ ] **Paso 2:** correr → FALLA.
- [ ] **Paso 3:** implementar en `censar`, después del bucle de veredictos:
  - `_pon_de(herr, config, tenant, sn) -> tuple[str, str, str] | None`, que usa `ejecutor_http.ejecutar` con `{argumento_serial: sn}` y `_del_proveedor` para cada campo;
  - `_pon_de_la_caja(pones: list[tuple]) -> tuple | None`.
  - Una excepción del ejecutor se traga **por tipo** (`registrar(...)`, sin `str(e)`) y da `None`.
- [ ] **Paso 4:** correr → `[OK]`, más la guarda de núcleo.
- [ ] **Paso 5:** commit: «El censo dice en qué puerto PON está la caja y avisa del precinto que figura en otro».

### Tarea 3: La señal de dirección, calculada en código

**Archivos:**
- Crear: `nucleo/seguimiento/direcciones.py`. Una responsabilidad: comparar direcciones de una misma zona.
- Modificar: `nucleo/seguimiento/censo_de_caja.py`, que la usa.
- Prueba: `tests/test_direcciones.py` (nueva, mismo estilo `afirmar`) y la sección `12.` de `tests/test_censo_de_caja.py`.

**Interfaces:**
- Produce:
  - `normalizar(direccion: str | None) -> frozenset[str]` (palabras);
  - `similitud(a: frozenset, b: frozenset) -> float` (Jaccard; 0.0 si alguna está vacía);
  - `parecidos(direcciones: list[str | None]) -> list[float | None]`, la similitud máxima de cada una contra las demás. `None` si la caja tiene menos de 3 direcciones no vacías, o si esa dirección está vacía.
- `censar` suma por precinto:
  - `"similitud_de_direccion": float | None` (la peor de sus filas, redondeada a 2 decimales);
  - `"direccion": "se_parece"|"no_se_parece"|"sin_dato"`. Con `umbral_de_direccion is None`, `direccion` es siempre `sin_dato`.

- [ ] **Paso 1: pruebas que fallan** en `tests/test_direcciones.py`:
  - `normalizar("Cra 10 # 20-30 Barrio Centro") == normalizar("carrera 10 no 20 30 br centro")`;
  - `normalizar("CALLE 5") == normalizar("cl 5")`;
  - `normalizar("")`, `normalizar(None)` y `normalizar("# - .")` dan `frozenset()` (foco 4);
  - `similitud` de dos iguales es 1.0, y de dos vacías es 0.0;
  - `parecidos` con 2 direcciones → `[None, None]`;
  - con 4 de una misma zona y 1 de otra, la de otra zona tiene el valor más bajo y menor que 0.25.

  En `tests/test_censo_de_caja.py` §12:
  - con `umbral_de_direccion=0.25`, el precinto de otra zona da `no_se_parece` y los demás `se_parece`;
  - con `umbral_de_direccion=None`, todos `sin_dato` pero con `similitud_de_direccion` numérica;
  - **también un precinto `libre`** recibe la señal;
  - `umbral_de_direccion=0` → nadie da `no_se_parece` (foco 3);
  - en `repr(resultado)` no aparece ninguna dirección del fixture.
- [ ] **Paso 2:** correr las dos → FALLA.
- [ ] **Paso 3:** implementar.
  - Abreviaturas, exactas del diseño: `cra|kra|carrera|kr→cr`, `calle|cll|cl→cl`, `diagonal|dg→dg`, `transversal|tv|tr→tv`, `avenida|av→av`, `manzana|mz→mz`, `casa|cs→cs`, `barrio|br→br`.
  - Relleno que se quita: `no`, `numero`, `#`, `n°`.
  - Se usan las direcciones de **todas** las filas de todos los precintos, cancelados incluidos.
- [ ] **Paso 4:** correr → `[OK]` las dos, más la guarda de núcleo.
- [ ] **Paso 5:** commit: «El censo compara las direcciones de los clientes de la caja, con código y sin sacarlas del motor».

### Tarea 4: La plataforma guarda las señales y arma los avisos

**Archivos:**
- Modificar: `django-crm/backend/campo/censo_de_caja.py`
- Crear: `django-crm/backend/campo/migrations/00NN_censo_con_pon.py` (`makemigrations campo`; NN = el siguiente libre: mirar que no choque con origin antes de commitear).
- Crear: `django-crm/backend/campo/management/commands/medir_direcciones_del_censo.py`
- Prueba: `django-crm/backend/campo/tests/test_censo_de_caja.py`, sección `G`.

**Interfaces:**
- Consume: la respuesta de `censar` de las Tareas 2 y 3.
- Produce:
  - `CensoDeCaja.pon_de_la_caja = JSONField(null=True, blank=True)`;
  - `LineaDeCenso.pon = CharField(max_length=12, blank=True, default="")`, `.direccion` (igual) y `.similitud_de_direccion = FloatField(null=True, blank=True)`;
  - constantes `AVISO_OTRO_PON`, `AVISO_DIRECCION`, con los textos exactos de las restricciones;
  - `texto_del_pon(pon: dict | None) -> str` (vacío si es None);
  - `para_el_tecnico()` de la línea suma `"aviso": str` (vacío o un aviso; si hay los dos, el de PON). El del censo suma `"pon_de_la_caja": str` (el texto);
  - `para_la_oficina()` suma, en una línea `sin_cliente` con PON de la caja, `"donde_buscar": str` (el texto de «Búscalo en…»).

- [ ] **Paso 1: pruebas que fallan** (motor falso con `pon_de_la_caja` y las señales):
  - `consultar` guarda `pon`, `direccion` y `similitud_de_direccion`;
  - un `pon` igual a `"raro"` queda `sin_dato` (foco 5);
  - el técnico ve `aviso == AVISO_OTRO_PON` en la línea `otro_pon`, y `censo["pon_de_la_caja"] == "Puerto PON de la caja: OLT-X7 · tarjeta 1 · puerto 3 (CTO 56)"`;
  - la oficina ve `donde_buscar` en la línea `sin_cliente`;
  - **sin** `pon_de_la_caja` no hay `donde_buscar`;
  - el JSON del técnico no contiene `similitud`;
  - `call_command("medir_direcciones_del_censo")` imprime los cortes 0.20, 0.25 y 0.30, separados entre «usados» y «resto», y ninguna dirección. Con cero censos imprime «sin censos con dirección».
- [ ] **Paso 2:** correr (contenedor `dexter-local-backend` con `pg-rev3`, `--reuse-db`) → FALLA.
- [ ] **Paso 3:** implementar y generar la migración.
- [ ] **Paso 4:** correr → verde `test_censo_de_caja.py` entero.
- [ ] **Paso 5:** commit: «La plataforma guarda el PON de la caja y avisa al técnico y a la oficina del precinto que no cuadra».

### Tarea 5: La app muestra el aviso y el PON de la caja

**Archivos:**
- Modificar: `apps/tecnicos-mobile/lib/features/censo_de_caja/censo_de_caja.dart`
- Modificar: `apps/tecnicos-mobile/pubspec.yaml` → `1.0.41+41`
- Prueba: `apps/tecnicos-mobile/test/censo_de_caja_test.dart`

**Interfaces:** consume `censo["pon_de_la_caja"]` (texto) y `precinto["aviso"]` (texto) de la Tarea 4. Sin lógica: si viene vacío, no se dibuja.

- [ ] **Paso 1: prueba que falla.** `_ApiFalsa._listo` suma `'pon_de_la_caja': 'Puerto PON de la caja: OLT-X7 · tarjeta 1 · puerto 3'` y `'aviso'` en la línea `0123`. Se afirma:
  - `find.text('Puerto PON de la caja: OLT-X7 · tarjeta 1 · puerto 3')` aparece una vez;
  - el aviso aparece una vez;
  - con `aviso: ''` no aparece.
- [ ] **Paso 2:** correr esa prueba → FALLA.
- [ ] **Paso 3:** implementar. El aviso va en `AppColors.precaucion`, debajo del motivo; el PON va debajo de «Caja …».
- [ ] **Paso 4:** correr → verde.
- [ ] **Paso 5:** commit: «El técnico ve en qué puerto PON está la caja y qué precinto no cuadra (app 1.0.41)».

### Tarea 6: La web de la oficina muestra las señales y edita la configuración nueva

**Archivos:**
- Modificar: `django-crm/frontend/src/routes/(app)/supervisor-noc/censos/+page.svelte` y `+page.server.js`
- Prueba: `django-crm/frontend/src/routes/(app)/supervisor-noc/censos/page-server.test.js`

**Interfaces:** consume `para_la_oficina()` (Tarea 4: `aviso`, `donde_buscar`, `pon_de_la_caja`) y la config del motor (Tarea 1: `estados_con_onu`, `umbral_de_direccion`, `tiene_el_pon`).

- [ ] **Paso 1: prueba que falla** en `page-server.test.js`:
  - la acción de guardar manda `estados_con_onu: ['Activo', 'Suspendido']` a partir del textarea `"Activo\nSuspendido"`;
  - un umbral `"0,25"` llega como `0.25`;
  - un umbral vacío llega como `null`;
  - un umbral `"abc"` vuelve con error sin llamar al backend.
- [ ] **Paso 2:** vitest en `node:24-slim` → FALLA.
- [ ] **Paso 3:** implementar.
  - El formulario suma «Estados con ONU (uno por línea)» y «Umbral de dirección (0 a 1; vacío = sin aviso)».
  - La tabla de censos muestra el PON de la caja, el aviso de cada precinto y `donde_buscar`.
- [ ] **Paso 4:** vitest → verde, y `vite build` limpio (en contenedor, unos 11 min).
- [ ] **Paso 5:** commit: «La oficina ve dónde buscar un precinto sin cliente y configura las señales nuevas del censo».

### Tarea 7: Revisiones, mutaciones y registro

- [ ] **Paso 1:** en paralelo, `revisor-de-pii` (direcciones, `sn_onu`, log) y `verificador-de-api`:
  - que `get_onu_details` trae `olt_id`, `olt_name`, `board`, `port` y `odb_name` con esos nombres;
  - que la fila de `/api/clientes/?usuario_cpe=` trae `sn_onu` y `direccion`.

  Corregir lo que encuentren.
- [ ] **Paso 2:** mutaciones **sobre copias**. Tienen que morir las tres:
  1. que la señal de PON cambie el veredicto a `revisar`;
  2. quitar el tope de 24;
  3. tratar `sin_dato` como `otro_pon`.
- [ ] **Paso 3:** `auditor-independiente` sobre la rama.
- [ ] **Paso 4:** PRD, §8.62: qué se decidió, lo verificado y lo no verificado. Commit.
- [ ] **Paso 5:** entregar al usuario, con lo que **falta en producción** (no se aplica solo):
  1. escribir en la base de producción `estados_con_onu`, la herramienta `leer_pon_de_onu` y los dos `campo_*`, con `editor._editar` (la herramienta) y la pantalla (estados);
  2. correr `diferencias_config.py rapilink` y `evaluar.py rapilink --humo --base`;
  3. pasadas unas semanas, `medir_direcciones_del_censo` para elegir el umbral.

# La foto coteja lo escrito — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cuando el técnico fotografía la cédula, el recibo o el precinto, el teléfono lee el texto de la foto y avisa al lado del dato si lo escrito no coincide, con «Usar el de la foto» cuando sabe qué número dice.

**Architecture:**
- La plantilla marca cada foto con `cotejar` (`documento` | `direccion` | `precinto`): la valida y la escribe `campo/plantillas.py`, y la edita la pantalla de Plantillas.
- La app lee el texto en el equipo, con Google ML Kit detrás de una interfaz falseable, y lo guarda solo en memoria.
- Funciones puras en Dart comparan. Los avisos van en la pantalla del contrato (documento, nombre y dirección) y debajo del dato «precinto del cliente».
- El motor (`nucleo/`) no se toca.

**Tech Stack:** Django 6 (pytest contra PostgreSQL), SvelteKit/Svelte 5, Flutter 3.47 (`google_mlkit_text_recognition`).

**Spec:** `SPEC/objetivos/cotejo-foto-datos.md`. Léase completo antes de la tarea 1.

## Global Constraints

- Nunca corrige solo, nunca frena: no se toca `puedeConfirmar`, ni la confirmación del contrato, ni el cierre.
- El texto leído de una foto **no sale del teléfono**: no va a ningún log (`print`, `debugPrint`, `logger`), ni a la sincronización, ni a la base local. Solo vive en memoria.
- Una foto sin `cotejar` no se lee.
- Ante la duda se calla: «no se pudo leer», nunca un aviso amarillo dudoso.
- Se coteja el documento solo si el tipo es «Cédula de ciudadanía» o «Cédula de extranjería» y el número escrito es solo dígitos.
- En el precinto, el cero de adelante cuenta: «0514» ≠ «514».
- Textos exactos, que fija la spec:
  - «La cédula dice {n}»
  - «El precinto de la foto dice {n}»
  - «En la cédula no aparece «{palabra}»: revísalo»
  - «La dirección no coincide con la del recibo: revísala»
  - «Coincide con la cédula»
  - «Coincide con el recibo»
  - «Coincide con la foto» (precinto)
  - «No se pudo leer la foto: revísalo a mano»
  - «Corregido con la foto de la cédula»
  - Botones: «Usar el de la foto» y «Dejar el mío».
- **Git:**
  - Stage por rutas explícitas; nunca `.pnpm-store`, nunca `git add .`.
  - Commits en español que dicen el efecto, terminados en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Sin push: push = deploy, y lo pide el usuario.
- **Comandos:**
  - Backend: `MSYS_NO_PATHCONV=1 docker run --rm --link pg-rev3:db -e TEST_DATABASE_URL=postgres://app_test:app_test@db:5432/dbnota -v C:/wt-cierre/django-crm/backend:/app -w /app dexter-local-backend:latest /opt/venv/bin/pytest <ruta> --reuse-db --no-cov -p no:randomly -p no:cacheprovider -q`
  - App: `MSYS_NO_PATHCONV=1 docker run --rm -v C:/wt-cierre/apps/tecnicos-mobile:/app -w /app dexter/flutter-apk:3.47.8 flutter test <ruta>`. Después, `git -C C:/wt-cierre checkout -- apps/tecnicos-mobile/linux apps/tecnicos-mobile/macos apps/tecnicos-mobile/windows` si quedaron modificados.
  - Svelte: compilar con `svelte/compiler` en `node:24-slim`, como se hizo con `censos/+page.svelte`.

## Review Focus

1. **Números con puntos o espacios.** «1.098.765.432» o «1 098 765 432» en la foto, con «1098765432» escrito, tiene que dar coincide → prueba en la tarea 3.
2. **Varias corridas largas en la foto.** El reverso de la cédula trae fechas y el NUIP; el recibo, números de cuenta. Si dos candidatas quedan igual de cerca, no se propone ninguna → tarea 3.
3. **Cero de adelante.** Escrito «514» con la foto «0514» da no coincide, y la propuesta es «0514» → tarea 3.
4. **Tildes y eñes.** «MUÑOZ» escrito y «MUNOZ» leído (u otra vuelta) coincide → tarea 3.
5. **Editar después de «Dejar el mío».** El aviso se vuelve a evaluar con el valor nuevo → tarea 5.

---

### Task 1: La marca `cotejar` en la plantilla (backend)

**Files:**
- Modify: `django-crm/backend/campo/plantillas.py`. Tres lugares:
  - en `componer`, junto a `solo_en_la_plataforma` (~línea 671);
  - en `leer_definicion`, junto a la otra marca (~línea 972);
  - la validación de unicidad, después del bucle de evidencias.
- Create: `django-crm/backend/campo/tests/test_fotos_que_cotejan.py`

**Interfaces:**
- Produces:
  - `COTEJAR = ("documento", "direccion", "precinto")` en `plantillas.py`;
  - en el esquema compuesto, `evidencias[i]["cotejar"]`, presente solo si está marcada;
  - errores `ErrorPlantilla("COTEJAR_INVALIDO" | "COTEJAR_REPETIDO" | "COTEJAR_SIN_PRECINTO", …)`.

- [ ] **Step 1: Escribir las pruebas** en `test_fotos_que_cotejan.py`, armando la definición como `test_fotos_solo_en_la_plataforma.py::test_e1` (`componer` y después `leer_definicion`):
  - `test_a1_componer_escribe_la_marca_y_leer_la_devuelve`: dos fotos `documento` (delante y detrás), una `direccion`, una `precinto`, más un dato con `al_proveedor: precinto_del_cliente`. El esquema trae `cotejar` en las cuatro, y `leer_definicion` las devuelve iguales.
  - `test_a2_sin_marca_no_aparece_la_clave`: `"cotejar" not in` la foto sin marca, ni con `""`.
  - `test_b1_un_valor_desconocido_es_COTEJAR_INVALIDO`: `cotejar: "cedula"`.
  - `test_b2_dos_fotos_de_direccion_es_COTEJAR_REPETIDO`. Lo mismo con dos `precinto`. Dos `documento` sí se pueden.
  - `test_b3_precinto_sin_dato_precinto_del_cliente_es_COTEJAR_SIN_PRECINTO`.
  - `test_c1_guardar_sin_tocar_no_cambia_nada`: componer → leer → componer da `_para_comparar` igual, como la autoprueba de ida y vuelta de 8d4e4435.
- [ ] **Step 2: Correrlas.** Expected: FAIL. La clave no existe.
- [ ] **Step 3: Implementar.**
  - `componer`: valida `cotejar` contra `COTEJAR` y lo copia solo si no está vacío.
  - Después del bucle: `direccion` y `precinto` aparecen como mucho una vez, y `precinto` exige un `campos[j]["al_proveedor"] == "precinto_del_cliente"`.
  - `leer_definicion`: devuelve `"cotejar": e.get("cotejar", "")`.
  - Mensajes en español con el título de la foto, como `_marca_al_proveedor`.
- [ ] **Step 4: Correr.** El archivo nuevo, más `test_fotos_solo_en_la_plataforma.py`, `test_plantillas_editables.py` y `test_plantilla_no_se_publica_rota.py`. Expected: todo PASS.
- [ ] **Step 5: Comprobar que la clave llega al teléfono.** Buscar cómo el detalle del trabajo serializa `esquema["evidencias"]`, partiendo de `es_captura`, que la app ya lee en `de_donde_sale_la_foto.dart:36`.
  - Si se copia entera, no hay nada que hacer.
  - Si se filtra por claves, agregar `cotejar` y una prueba de que llega.
- [ ] **Step 6: Commit.** «Una foto de la plantilla puede marcarse para cotejar la cédula, la dirección o el precinto».

### Task 2: El selector en el editor de Plantillas (web)

**Files:**
- Modify: `django-crm/frontend/src/routes/(app)/supervisor-noc/plantillas/+page.svelte`:
  - `agregarFoto` (~línea 92);
  - el bloque de cada foto, junto a «solo en la plataforma» (~línea 632);
  - la vista previa (~línea 737).

**Interfaces:**
- Consumes: la clave `cotejar` de la tarea 1.

- [ ] **Step 1: Implementar.**
  - En `agregarFoto`, `cotejar: ''`.
  - En el bloque de cada foto, un `<select bind:value={e.cotejar}>` con la etiqueta «Comparar con» y estas opciones:
    - `''` → «—»
    - `documento` → «Cédula del contrato»
    - `direccion` → «Dirección del contrato»
    - `precinto` → «Precinto del cliente»
  - Debajo del selector, una línea secundaria: «El teléfono lee la foto y avisa si no coincide con lo escrito. No corrige solo.»
  - En la vista previa, `· compara con {etiqueta}` cuando está marcada.
- [ ] **Step 2: Compilar** con `svelte/compiler` (`generate:'server'`). Expected: «COMPILA sin avisos», y el código contiene `cotejar`.
- [ ] **Step 3: Correr** el vitest de la carpeta de plantillas, si existe (`src/routes/(app)/supervisor-noc/plantillas/`). Expected: los mismos resultados que en origin. Los rojos previos de `v2/` no cuentan.
- [ ] **Step 4: Commit.** «El editor de plantillas deja elegir con qué dato se compara cada foto».

### Task 3: Las comparaciones (Dart puro)

**Files:**
- Create: `apps/tecnicos-mobile/lib/core/cotejo/cotejo_de_foto.dart`
- Create: `apps/tecnicos-mobile/test/cotejo_de_foto_test.dart`

**Interfaces:**
- Produces:
  ```dart
  enum EstadoDeCotejo { coincide, noCoincide, noSePudoLeer }
  class ResultadoDeCotejo {
    final EstadoDeCotejo estado;
    final String? propuesta;          // solo en números, solo si hay UNA candidata clara
    final List<String> faltan;        // solo en nombre
  }
  ResultadoDeCotejo cotejarNumero(String escrito, String textoLeido, {required int minimoDeDigitos, required int maximoDeDiferencias});
  ResultadoDeCotejo cotejarNombre(String nombre, String apellido, String textoLeido);
  ResultadoDeCotejo cotejarDireccion(String escrita, String textoLeido);
  const int digitosMinimosDocumento = 6, diferenciasDocumento = 2;
  const int digitosMinimosPrecinto = 3, diferenciasPrecinto = 1;
  const double umbralDireccion = 0.5;
  ```

- [ ] **Step 1: Escribir las pruebas**, una por regla:
  - **Número:**
    - «1098765432» contra «NUMERO 1.098.765.432» y contra «1 098 765 432» → coincide;
    - «1098765423» contra «1.098.765.432» → noCoincide, con propuesta «1098765432»;
    - **dos candidatas igual de cerca** → noCoincide sin propuesta;
    - foto sin corridas de 6 dígitos, o con corridas lejanas → noSePudoLeer;
    - precinto «514» contra «PRECINTO 0514» → noCoincide, con propuesta «0514»;
    - precinto «0514» contra «0514» → coincide;
    - escrito vacío → noSePudoLeer.
  - **Nombre:**
    - «Juan», «Pérez Muñoz» contra «JUAN PEREZ MUNOZ» → coincide;
    - contra «JUAN PEREZ» → noCoincide, con faltan `["MUÑOZ"]` (la palabra como la escribió el técnico, en mayúsculas);
    - contra un texto sin ninguna de las palabras → noSePudoLeer.
  - **Dirección:**
    - «Cra 10 # 5-20» contra un recibo con «CARRERA 10 NO 5 20» → coincide;
    - contra «CALLE 80 # 12-40» → noCoincide;
    - contra un texto de menos de 5 palabras → noSePudoLeer.
- [ ] **Step 2: Correr.** Expected: FAIL, el archivo no existe.
- [ ] **Step 3: Implementar.**
  - **Corridas de dígitos:** se unen los dígitos separados por `.`, `,` o un espacio. Se descartan las de largo menor a `minimoDeDigitos`.
  - **Candidata:** distancia de Levenshtein ≤ `maximoDeDiferencias` y largo ±1. La propuesta solo existe si hay **una** candidata a la distancia mínima.
  - **Normalización:** sin tildes, `ñ→n`, mayúsculas, signos a espacio.
  - **Abreviaturas de dirección:** copiar la tabla de `nucleo/seguimiento/direcciones.py::normalizar`, con un comentario que la nombre.
  - **Dirección:** proporción de las palabras escritas que aparecen en el texto. Por debajo de `umbralDireccion` → noCoincide.
  - Cada constante lleva un comentario con su motivo, y aclara que se afina con uso.
- [ ] **Step 4: Correr.** Expected: PASS.
- [ ] **Step 5: Commit.** «La app sabe comparar un número, un nombre y una dirección contra el texto de una foto».

### Task 4: Leer el texto de las fotos marcadas

**Files:**
- Modify: `apps/tecnicos-mobile/pubspec.yaml`. Agregar `google_mlkit_text_recognition`, en la última versión estable que compile con Flutter 3.47 y tenga al menos 2 semanas de publicada.
- Create: `apps/tecnicos-mobile/lib/core/cotejo/texto_de_las_fotos.dart`
- Create: `apps/tecnicos-mobile/test/texto_de_las_fotos_test.dart`

**Interfaces:**
- Produces:
  ```dart
  abstract class LectorDeTexto { Future<String?> leer(String rutaDeArchivo); }   // null = no se pudo
  class LectorDeTextoEnElEquipo implements LectorDeTexto { ... }                  // ML Kit, script latino
  class TextoDeLasFotos {
    TextoDeLasFotos({LectorDeTexto? lector, required Future<List<Map<String, dynamic>>> Function() evidenciasDeLaOrden});
    /// marca -> texto leído. 'documento' junta el de todas sus fotos.
    Future<Map<String, String>> leer(List<dynamic> requisitosDeEvidencia);
  }
  ```

- [ ] **Step 1: Escribir las pruebas**, con un `LectorDeTexto` falso que cuenta llamadas:
  - devuelve `{documento: "…delante… …detrás…", direccion: "…", precinto: "…"}`;
  - **no lee** las fotos sin `cotejar`;
  - por requisito usa la **última** evidencia;
  - un archivo que no existe en el teléfono deja la marca **ausente**, no vacía;
  - leer dos veces el mismo archivo llama al lector **una** vez (caché en memoria por ruta);
  - una excepción del lector deja la marca ausente y no se propaga.
- [ ] **Step 2: Correr.** Expected: FAIL.
- [ ] **Step 3: Implementar.**
  - `LectorDeTextoEnElEquipo`: usa `TextRecognizer(script: TextRecognitionScript.latin)`, devuelve `recognizedText.text` y cierra el reconocedor.
  - No registra **nada** del texto. En un error, a lo sumo el tipo de la excepción.
  - Las evidencias salen de `LocalDatabase.getEvidenciasOrden` (`archivo_path`, `requisito_id`).
- [ ] **Step 4: Correr.** Expected: PASS. Correr también `flutter pub get` y una compilación (`flutter build apk --debug` o el script de la APK) para ver que el paquete enlaza.
- [ ] **Step 5: Commit.** «La app lee en el teléfono el texto de las fotos que la plantilla marca para cotejar».

### Task 5: Los avisos en la pantalla del contrato

**Files:**
- Create: `apps/tecnicos-mobile/lib/core/cotejo/aviso_de_cotejo.dart`
- Modify: `apps/tecnicos-mobile/lib/features/contrato/contrato_screen.dart`:
  - el constructor, que recibe `TextoDeLasFotos? textoDeLasFotos` para pruebas;
  - `_campo('nombre')` / `_campo('apellido')`, `_dosCampos('numero_documento', …)` y el campo `direccion`;
  - el aviso `_documentoDistinto` (~línea 1034).
- Modify: `apps/tecnicos-mobile/test/contrato_screen_test.dart`

**Interfaces:**
- Consumes: tareas 3 y 4.
- Produces: `AvisoDeCotejo({required ResultadoDeCotejo resultado, required String textoCoincide, required String Function(String) textoPropuesta, VoidCallback? alUsar, VoidCallback? alDejar})`.

- [ ] **Step 1: Escribir las pruebas de widget**, con `TextoDeLasFotos` falso:
  - documento mal escrito → «La cédula dice 1098765432». Tocar «Usar el de la foto» → el campo vale eso, y en lugar de «Este no es el documento de la solicitud…» se ve «Corregido con la foto de la cédula»;
  - «Dejar el mío» esconde el aviso; **cambiar el valor lo hace volver** (Review Focus 5);
  - nombre al que le falta una palabra → «En la cédula no aparece «PEREZ»: revísalo», sin botón «Usar»;
  - dirección que no coincide → «La dirección no coincide con la del recibo: revísala»;
  - tipo «Pasaporte», o un número con letras → **sin aviso** de documento;
  - «A nombre de otra persona» → coteja contra lo que se escribe ahora;
  - sin foto en el teléfono → **ningún** aviso;
  - con avisos en amarillo, el botón de confirmar sigue habilitado como antes.
- [ ] **Step 2: Correr.** Expected: FAIL.
- [ ] **Step 3: Implementar.**
  - Lee el texto una vez al abrir, con `TextoDeLasFotos` y los requisitos de la orden local (`formulario_evidencias_json`).
  - Recalcula en cada cambio de los controladores.
  - «Dejar el mío» guarda el valor que se dejó, y el aviso vuelve si el valor cambia.
  - `noSePudoLeer` se ve en gris.
  - Si todo coincide, «Coincide con la cédula» o «Coincide con el recibo».
- [ ] **Step 4: Correr** la prueba nueva, `contrato_screen_test.dart` y `contrato_firma_en_el_proveedor_test.dart`. Expected: PASS.
- [ ] **Step 5: Commit.** «El contrato avisa si el documento, el nombre o la dirección no coinciden con la cédula y el recibo».

### Task 6: El aviso del precinto en el formulario

**Files:**
- Modify: el widget del dato de texto, en `apps/tecnicos-mobile/lib/features/ejecucion/campo_del_formulario.dart` y/o `widgets/formulario_de_campo.dart`. Va donde se dibuja el campo con `al_proveedor == 'precinto_del_cliente'`; el valor se guarda por el mismo camino que una tecla (`saveDatoCampo`).
- Modify: `apps/tecnicos-mobile/test/ejecucion_formulario_test.dart`, o crear `test/cotejo_del_precinto_test.dart`.

**Interfaces:**
- Consumes: tareas 3, 4 y 5 (`AvisoDeCotejo`, `cotejarNumero` con las constantes de precinto).

- [ ] **Step 1: Escribir las pruebas:**
  - precinto «514» con la foto «0514» → «El precinto de la foto dice 0514». «Usar el de la foto» guarda «0514» (se ve en el campo y en `saveDatoCampo`);
  - coincide → «Coincide con la foto»;
  - sin foto marcada `precinto` → nada;
  - un dato de texto que **no** es `precinto_del_cliente` → nada.
- [ ] **Step 2: Correr.** Expected: FAIL.
- [ ] **Step 3: Implementar**, reusando `AvisoDeCotejo`. El texto se lee de nuevo cuando la foto del precinto cambia.
- [ ] **Step 4: Correr** la prueba nueva y `ejecucion_formulario_test.dart`. Expected: PASS.
- [ ] **Step 5: Commit.** «El dato del precinto avisa si no coincide con su foto».

### Task 7: Versión, medición y cierre

**Files:**
- Modify: `apps/tecnicos-mobile/pubspec.yaml` → `version: 1.0.42+42`
- Modify: `PRD.md`, con una sección §8.63 nueva y el formato de las §8.60–8.62. Dice qué se decidió, cómo vive, qué se VERIFICÓ y qué NO.

- [ ] **Step 1: Correr la suite completa de la app** (`flutter test`). Expected: los mismos rojos que antes del bloque, ninguno nuevo. Nombrar cualquier rojo.
- [ ] **Step 2: Compilar la APK 1.0.42** con el script del scratchpad (`compilar_apk_4X.sh`, sed desde el de la 1.0.41).
  - Anotar el tamaño contra la 1.0.41 (`C:\Users\Usuario\Downloads\dexter-campo-1.0.41.apk`).
  - Copiarla a `C:\Users\Usuario\Downloads\dexter-campo-1.0.42.apk`.
- [ ] **Step 3: Buscar que el texto leído no vaya a ningún log.** `grep -rn "print\|debugPrint\|log(" lib/core/cotejo/`. Expected: ninguna línea que reciba el texto leído.
- [ ] **Step 4: Escribir la §8.63 del PRD.** Incluye el tamaño medido y lo que queda por medir en la calle: cuántas fotos no se leen y cuántos avisos son falsos.
- [ ] **Step 5: Commit.** «La app 1.0.42 coteja la cédula, el recibo y el precinto contra sus fotos».
- [ ] **Step 6: Pasos para el usuario**, después del push que él pida:
  1. Marcar en la plantilla «Instalación de fibra», en Plantillas, la cédula (delante y detrás) como «Cédula del contrato», el recibo como «Dirección del contrato» y la foto del precinto como «Precinto del cliente».
  2. `repuntar_plantilla` si las órdenes abiertas tienen que tomar la versión nueva (como con la v9).
  3. Instalar la 1.0.42 y probarla con una cédula real, a propósito con un dígito mal.

# Pasos de la instalación más claros — plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (el usuario eligió «directo»). Steps use checkbox (`- [ ]`) syntax.

**Goal:** que la plantilla pueda declarar verificaciones sin «No aplica», con texto propio, con lista para marcar o que se marcan solas con el contrato; que «Comprobar conexión» se ubique por paso; que «Falta» nombre el dato; ayuda y botones más claros. Todo entra en la **misma** app 1.0.43, junto con los arreglos del cotejo.

**Spec:** `SPEC/objetivos/pasos-de-instalacion-mas-claros.md`.

## Global Constraints

- Lo que varía por empresa va en la plantilla, no en un `if` (CLAUDE.md §3.3).
- El valor guardado de una verificación sigue siendo «Hecho»: `texto_del_boton` lo cambia solo la pantalla.
- **Una sola compilación** de APK, al final, después de la revisión (memoria `feedback_una_compilacion_por_tanda`).
- Comandos, git y textos: igual que en `SPEC/objetivos/cotejo-foto-datos.plan.md` (Global Constraints). Sin push sin pedido.

## Review Focus

1. **Una plantilla vieja sin las claves nuevas** se tiene que ver igual que hoy («Hecho / No aplica», conexión donde estaba) → tareas 1, 3 y 4.
2. **Desmarcar un sub-ítem de una lista ya «Hecho»** deja el dato sin hacer, y guardarlo no rompe el validador del servidor → tarea 3.
3. **El contrato sin señal:** no se marca y no se desmarca nada → tarea 4.
4. **«Falta» con muchos datos:** se nombran 3 y «y N más» → tarea 5.
5. **Un `se_marca_con` obligatorio sin contrato** sigue frenando el cierre como cualquier obligatorio → tarea 4.

---

### Task 1: Las claves nuevas en la plantilla (backend)
**Files:** `django-crm/backend/campo/plantillas.py` (`componer`, rama CHECKLIST ~línea 635; `leer_definicion` ~968; `BOTONES_DE_PASO` ~125). Test: `django-crm/backend/campo/tests/test_verificaciones_de_la_plantilla.py`.
**Produces:** en el campo compuesto, `sin_no_aplica: True`, `texto_del_boton: str`, `lista: [str]` y `se_marca_con: "contrato"`, cada uno solo si se declara. Con `sin_no_aplica`, `reglas.options == ["Hecho"]`. `BOTONES_DE_PASO` incluye `"conexion"`.
- [ ] Pruebas:
  - ida y vuelta de las cuatro claves;
  - sin claves, igual que hoy (`options == ["Hecho","No aplica"]`);
  - `lista` con 1 ítem o con 9 → `ErrorPlantilla("LISTA_INVALIDA")`;
  - `lista` y `se_marca_con` juntos → `ErrorPlantilla("VERIFICACION_INVALIDA")`;
  - `se_marca_con: "otra"` → `VERIFICACION_INVALIDA`;
  - `botones_por_paso` acepta `conexion`;
  - el validador (`validar_campos_tecnicos`) acepta «Hecho» y rechaza «No aplica» en un dato `sin_no_aplica`.
- [ ] Verlas fallar, implementar y verlas pasar. Correr también `test_plantillas_editables.py` y `test_fotos_que_cotejan.py`.
- [ ] Commit: «Una verificación de la plantilla puede no tener «No aplica», llevar su propio botón, una lista para marcar o marcarse sola con el contrato».

### Task 2: El editor de Plantillas (web)
**Files:** `django-crm/frontend/src/routes/(app)/supervisor-noc/plantillas/+page.svelte`. Va en el bloque de cada dato de tipo checklist y en `BOTONES_DE_PASO`, con `{id:'conexion', texto:'Comprobar conexión'}`.
- [ ] En un dato de verificación:
  - casilla «Sin «No aplica»»;
  - campo «Texto del botón (opcional)»;
  - cuadro «Lista para marcar (una por renglón)», que se convierte en lista con `listaDe`;
  - selector «Se marca solo con: — / el contrato».
- [ ] La vista previa lo dice.
- [ ] Compilar con `svelte/compiler`, sin avisos. Vitest de la carpeta: los mismos resultados que antes.
- [ ] Commit: «El editor de plantillas configura las verificaciones y dónde va «Comprobar conexión»».

### Task 3: La app dibuja las verificaciones
**Files:**
- `apps/tecnicos-mobile/lib/features/ejecucion/campo_del_formulario.dart`: campos `textoDelBoton`, `lista`, `seMarcaCon` y `esVerificacion` (`presentacion == 'checklist'`), leídos en `desdeEsquema`.
- `widgets/formulario_de_campo.dart`: `_opciones`, `_bloque`, y un widget nuevo `_ListaParaMarcar`.
- Test: `test/verificaciones_test.dart`.
- [ ] Pruebas de widget:
  - una opción con `texto_del_boton` «Informado» muestra un botón «Informado», y tocarlo guarda «Hecho»;
  - con `lista` de 4, marcar 3 no guarda nada y marcar la 4.ª guarda «Hecho»;
  - con el valor «Hecho», la lista se ve marcada entera, y desmarcar una guarda vacío (el mismo valor vacío que hoy deja una selección sin elegir; ver qué manda `_onFieldChanged`);
  - `se_marca_con: contrato` no tiene botones y dice «Pendiente: se marca solo cuando confirmes el contrato», o «Hecho: el contrato está confirmado»;
  - la ayuda queda **antes** de los botones (orden de los widgets);
  - el botón elegido lleva ✓.
- [ ] Verlas fallar, implementar y verlas pasar. Correr también `ejecucion_formulario_test.dart`, `campo_del_formulario_test.dart` y `cotejo_del_precinto_test.dart`.
- [ ] Commit: «La app dibuja las verificaciones como las declara la plantilla, con la ayuda arriba y botones que se ven elegidos».

### Task 4: Contrato que marca solo, y la conexión por paso
**Files:** `apps/tecnicos-mobile/lib/features/ejecucion/ejecucion_screen.dart` (al cargar, al volver de `ContratoScreen` y `_conexion()` / `sale('conexion')`). Test: `test/ejecucion_pantalla_test.dart` o uno nuevo.
- [ ] Pruebas:
  - con contrato (API falsa) y un dato `se_marca_con: contrato` → queda «Hecho»;
  - sin contrato → no se toca, y el cierre sigue pidiendo ese dato;
  - si la API falla → no se toca;
  - con botones por paso y sin `conexion` → no hay «Comprobar conexión»;
  - con `conexion` en el paso 3 → sale solo en el paso 3;
  - sin botones por paso → sale donde siempre.
- [ ] Verlas fallar, implementar y verlas pasar.
- [ ] Commit: «El contrato confirmado marca solo su verificación, y «Comprobar conexión» sale en el paso que diga la plantilla».

### Task 5: «Falta» nombra el dato
**Files:** `apps/tecnicos-mobile/lib/features/ejecucion/cierre_de_orden.dart` (`RequisitoDeCierre` + `faltantes: List<String>`) y `ejecucion_screen.dart:~2281` (el aviso). Test: `test/cierre_de_orden_test.dart`.
- [ ] Pruebas: los títulos de los datos obligatorios vacíos y de las fotos obligatorias sin tomar llegan en `faltantes`. El aviso dice «Falta: Cédula por delante · Valor de la instalación», y con más de 3, «… y N más».
- [ ] Verlas fallar, implementar y verlas pasar.
- [ ] Commit: «El aviso de lo que falta nombra cada dato y cada foto».

### Task 6: Los dos menores del cotejo que se ven en el teléfono
**Files:** `widgets/formulario_de_campo.dart` (`_AvisoDelPrecinto`: «Dejar el mío» se olvida si cambia el texto de la foto) y `lib/core/cotejo/texto_de_las_fotos.dart` (`olvidarTodo()` al cerrar sesión; buscar dónde se cierra la sesión).
- [ ] Prueba: una foto nueva del precinto vuelve a mostrar el aviso. Al cerrar sesión se llama `olvidarTodo`.
- [ ] Commit.

### Task 7: Revisión, versión y UNA compilación
- [ ] Suite completa de la app y backend de plantillas.
- [ ] Revisión final con un revisor nuevo sobre los commits de este plan **y** el arreglo del cotejo (`995db135`). Arreglar lo que salga.
- [ ] `version: 1.0.43+43`. PRD §8.64. Compilar **una vez** y copiar a Descargas.
- [ ] Commit. Pasos para el usuario: push (lo pide él); en Plantillas, ajustar «Instalación de fibra»:
  1. «Equipo configurado» con la lista de 4;
  2. «Cliente informado…» al final, sin «No aplica» y con el botón «Informado»;
  3. «Contrato creado y firmado» sin «No aplica» y «Se marca solo con: el contrato»;
  4. no darle paso a «Comprobar conexión».
  Después repuntar las órdenes abiertas.

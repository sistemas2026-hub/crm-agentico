import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:path/path.dart';
import 'package:sqflite/sqflite.dart';
import 'package:uuid/uuid.dart';

class LocalDatabaseChangeEvent {
  final String? orgId;
  final String? profileId;
  final String tabla;

  const LocalDatabaseChangeEvent({
    this.orgId,
    this.profileId,
    required this.tabla,
  });
}

/// De dónde salió el retrato de una orden.
///
/// No es lo mismo un detalle que un listado: el listado no trae formulario, ni
/// evidencias, ni diagnóstico, ni datos técnicos, ni la versión del esquema.
/// Si se guarda un listado como si fuera un detalle, esos campos se vacían —y
/// el teléfono pierde información que ya tenía, por un fallo de red pasajero.
///
/// La diferencia se decide por **procedencia**, nunca por el valor: un detalle
/// puede decir legítimamente que el formulario está vacío, y eso hay que
/// obedecerlo. Un listado no puede afirmar nada sobre ese campo, ni siquiera
/// que está vacío.
enum FuenteOrden {
  /// `GET /trabajos/{id}/`: puede afirmar todo, incluso que algo quedó vacío.
  detalle,

  /// `GET /trabajos/`: solo puede afirmar lo que trae.
  listado,
}

class LocalDatabase {
  /// Todavía no se sabe qué versión de esquema exige la orden.
  ///
  /// Pasa con una orden que se vio por primera vez en el listado mientras el
  /// detalle no llegaba: el listado no trae `tipo.schema_version`. Antes se
  /// guardaba un 1, que es la versión que esta aplicación sabe ejecutar — o
  /// sea, se afirmaba compatibilidad sin tener con qué. Un cero no afirma
  /// nada, y quien decide si la orden se puede trabajar lo trata como
  /// incompatible hasta que llegue el detalle.
  ///
  /// Es un centinela y no un `null` porque la columna es `NOT NULL DEFAULT 1`
  /// desde la v1: hacerla anulable obligaría a reconstruir la tabla, que es
  /// justo lo que ninguna migración de esta base hace.
  static const int versionEsquemaDesconocida = 0;

  static final LocalDatabase _instance = LocalDatabase._internal();
  factory LocalDatabase() => _instance;
  LocalDatabase._internal();

  Database? _db;

  static final StreamController<LocalDatabaseChangeEvent> _changeController =
      StreamController<LocalDatabaseChangeEvent>.broadcast();

  /// Stream broadcast para múltiples suscriptores que notifica cambios reactivos en SQLite
  static Stream<LocalDatabaseChangeEvent> get onDataChanged =>
      _changeController.stream;

  static void _notifyChange({
    String? orgId,
    String? profileId,
    required String tabla,
  }) {
    if (!_changeController.isClosed) {
      _changeController.add(
        LocalDatabaseChangeEvent(
          orgId: orgId,
          profileId: profileId,
          tabla: tabla,
        ),
      );
    }
  }

  static void resetForTesting() {
    _instance._db = null;
  }

  Future<Database> get database async {
    if (_db != null && _db!.isOpen) return _db!;
    _db = await _initDatabase();
    return _db!;
  }

  /// El archivo de la base. Solo las pruebas lo cambian.
  ///
  /// `flutter test` corre cada archivo de prueba en paralelo, y todos abrían
  /// la MISMA base: una suite que vacía tablas en su preparación le borraba
  /// las filas a la que corría al lado. Los fallos aparecían y desaparecían
  /// según el orden, que es la peor forma de fallar -- se culpa al último
  /// cambio y no al que comparte el archivo.
  static String _nombreDeArchivo = 'dexter_campo.db';

  /// Le da a este archivo de pruebas una base propia. Llamarlo antes de abrir.
  static void usarBaseDePruebas(String nombre) {
    _nombreDeArchivo = nombre;
    resetForTesting();
  }

  Future<Database> _initDatabase() async {
    final dbPath = await getDatabasesPath();
    final path = join(dbPath, _nombreDeArchivo);

    final db = await openDatabase(
      path,
      version: 34,
      onCreate: _onCreate,
      onUpgrade: _onUpgrade,
    );

    // Asignar keys estables a evidencias existentes que no tengan confirmacion_idempotency_key
    try {
      final sinConf = await db.query(
        'cola_evidencias',
        columns: ['id'],
        where: 'confirmacion_idempotency_key IS NULL',
      );
      for (final row in sinConf) {
        await db.update(
          'cola_evidencias',
          {'confirmacion_idempotency_key': const Uuid().v4()},
          where: 'id = ?',
          whereArgs: [row['id']],
        );
      }
    } catch (_) {}

    return db;
  }

  Future<void> _onUpgrade(Database db, int oldVersion, int newVersion) async {
    // v28: con cuantas ordenes arranco el dia, SELLADO.
    //
    // Hasta hoy la pantalla de inicio lo deducia de la lista descargada y
    // decia «arrancó con 38» al lado de un 2: las 36 cerradas de dias
    // anteriores estaban adentro. Se intento derivarlo de tres formas
    // distintas --filtrando por `completadaEn`, por estado, por fecha-- y las
    // tres eran una suposicion sobre un dato que puede faltar: una orden
    // cerrada hace un minuto todavia no trae su fecha de cierre. El numero se
    // retiro en vez de adivinar una cuarta vez.
    //
    // Sellarlo lo convierte en un hecho: el dia tuvo tantas, y eso se escribe
    // una vez y se lee. Ver `sellarArranqueDelDia`.
    //
    // TABLA PROPIA Y NO UNA COLUMNA DE `local_jornada`, aunque el comentario
    // que pedia esto dijera «una columna»: `guardarJornada` escribe con
    // `ConflictAlgorithm.replace`, asi que una columna ahi se borraria en
    // CADA sincronizacion -- el sello duraria hasta el proximo `mi-dia`. Es
    // el mismo motivo por el que la v27 puso la marca de sincronizacion
    // aparte.
    if (oldVersion < 28) {
      await _crearSelloDelArranque(db);
    }

    // v29 (13/11/2026): la LABOR de la orden (instalacion, correctivo...). La
    // app la usa para ofrecer el contrato del cliente solo en las
    // instalaciones. Aditiva y con la misma guarda de `table_info` que v13.
    if (oldVersion < 29) {
      final infoOr = await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final colsOr = infoOr.map((c) => c['name'] as String).toSet();
      if (infoOr.isNotEmpty && !colsOr.contains('labor')) {
        await db.execute('ALTER TABLE local_ordenes ADD COLUMN labor TEXT;');
      }
    }

    // v30 (26/11/2026): el MATERIAL QUE SE PRECARGA en el tipo de trabajo. El
    // usuario: «material utilizado, que sea precargado». Viene en el `tipo`
    // del detalle. Aditiva y con la misma guarda que v29.
    if (oldVersion < 30) {
      final infoOr = await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final colsOr = infoOr.map((c) => c['name'] as String).toSet();
      if (infoOr.isNotEmpty && !colsOr.contains('material_habitual_json')) {
        await db.execute(
            'ALTER TABLE local_ordenes ADD COLUMN material_habitual_json TEXT;');
      }
    }

    // v31 (26/11/2026): los PUNTOS DE TV del tipo de trabajo (conector,
    // spliters, cable). Viene en el `tipo` del detalle. Aditiva.
    if (oldVersion < 31) {
      final infoOr = await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final colsOr = infoOr.map((c) => c['name'] as String).toSet();
      if (infoOr.isNotEmpty && !colsOr.contains('puntos_de_tv_json')) {
        await db.execute('ALTER TABLE local_ordenes ADD COLUMN puntos_de_tv_json TEXT;');
      }
    }

    // v32 (27/11/2026): si la orden la revisa una PERSONA antes de cerrarse
    // (`tipo.valida_una_persona`). Con eso el botón del final dice «Enviar a
    // validación» y, aprobada, sale «Finalizar trabajo». Antes se adivinaba
    // por el código de la plantilla y en producción no coincidía (OT-501).
    // 1/0, o nulo si el detalle todavía no lo trajo. Aditiva.
    if (oldVersion < 32) {
      final infoOr = await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final colsOr = infoOr.map((c) => c['name'] as String).toSet();
      if (infoOr.isNotEmpty && !colsOr.contains('valida_una_persona')) {
        await db.execute('ALTER TABLE local_ordenes ADD COLUMN valida_una_persona INTEGER;');
      }
    }

    // v33 (04/12/2026): el TITULAR DEL CONTRATO elegido antes de la cédula. El
    // usuario: «poner el botón de a nombre de otra persona afuera, antes de
    // poner la cédula». Tabla propia: `local_ordenes` se reemplaza entera en
    // cada sincronización y la elección se perdería.
    if (oldVersion < 33) {
      await _crearTitularDelContrato(db);
    }

    // v34 (06/12/2026): LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACIÓN. El
    // usuario: «cómo se hace si el técnico se le olvidó activar la ONU». Si
    // esta orden lo exige y si ya quedó activada lo dice el servidor
    // (`tipo.pide_activar_onu`, `tipo.onu_activada`). 1/0, o nulo si el
    // detalle todavía no lo trajo: mientras, no se exige. Aditiva.
    if (oldVersion < 34) {
      final infoOr = await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final colsOr = infoOr.map((c) => c['name'] as String).toSet();
      for (final String columna in <String>['pide_activar_onu', 'onu_activada']) {
        if (infoOr.isNotEmpty && !colsOr.contains(columna)) {
          await db.execute('ALTER TABLE local_ordenes ADD COLUMN $columna INTEGER;');
        }
      }
    }

    // v15: el seguimiento de la intervencion, para poder leerlo sin señal.
    //
    // Es un espejo, como `local_jornada`: se reemplaza entero en cada
    // sincronizacion y NUNCA se edita desde el telefono. Esta fase solo lee; los
    // reportes que el tecnico escriba van a tener su propia cola.
    if (oldVersion < 15) {
      await _crearTablaDeSeguimiento(db);
    }

    // v16: la cola de los reportes que el tecnico escribe. Aditiva: un telefono
    // con media jornada sin subir no puede perderla por actualizar la app.
    if (oldVersion < 16) {
      await _crearColaDeSeguimiento(db);
    }

    // v17: el material de cada orden, para verlo sin señal.
    if (oldVersion < 17) {
      await _crearTablaDeMaterialesDeOrden(db);
    }

    // v19: las notificaciones de la plataforma, espejadas.
    //
    // No es un canal nuevo: `/api/notifications/` es el unico despachador del
    // sistema --el mismo que alimenta la campanita de la web-- y campo era la
    // unica parte que no lo usaba. Esto solo guarda lo que llega, para que se
    // pueda leer sin señal.
    if (oldVersion < 19) {
      await _crearTablaDeNotificaciones(db);
    }

    // v23: en qué orden quedó cada serie instalada (18/10/2026). Sin esto la
    // pantalla no podía decir cuál de las ONT iguales del baúl seguía en la
    // camioneta. Aditiva: el espejo del kit se reescribe entero en la próxima
    // sincronización, y hasta entonces la columna queda vacía.
    if (oldVersion < 23) {
      final List<Map<String, Object?>> info =
          await db.rawQuery('PRAGMA table_info(local_kit);');
      final Set<String> cols = <String>{
        for (final Map<String, Object?> c in info) c['name'].toString(),
      };
      if (cols.isNotEmpty && !cols.contains('series_instaladas_json')) {
        await db.execute(
          'ALTER TABLE local_kit ADD COLUMN series_instaladas_json TEXT;',
        );
      }
    }

    // v24: el orden del día que arma el Supervisor (29/10/2026). Aditiva: las
    // órdenes se vuelven a bajar en la próxima sincronización, y hasta entonces
    // la app ordena con su regla de siempre.
    if (oldVersion < 24) {
      final List<Map<String, Object?>> info =
          await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final Set<String> cols = <String>{
        for (final Map<String, Object?> c in info) c['name'].toString(),
      };
      if (cols.isNotEmpty && !cols.contains('orden_del_dia')) {
        await db.execute(
          'ALTER TABLE local_ordenes ADD COLUMN orden_del_dia INTEGER;',
        );
      }
      if (cols.isNotEmpty && !cols.contains('orden_del_dia_fecha')) {
        await db.execute(
          'ALTER TABLE local_ordenes ADD COLUMN orden_del_dia_fecha TEXT;',
        );
      }
    }

    // v26: las novedades de la cuadrilla (30/10/2026): «se pinchó la llanta».
    // Aditiva: una tabla nueva, vacía.
    // v27: CUANDO FUE LA ULTIMA VEZ QUE EL SERVIDOR CONTESTO
    // (CAMPO-DATA-036, 06/11/2026).
    //
    // La cola sabia CUANTO falta por enviar y no SI alguna vez llego. Con la
    // pastilla en «Pendiente · sin conexion», el tecnico no podia distinguir
    // «hace dos minutos que no sube» de «no sube desde ayer», y las dos cosas
    // se deciden distinto: la primera se espera, la segunda se reporta.
    //
    // Tabla propia y no una columna de `local_jornada`: esto no es de la
    // jornada --sobrevive a cerrarla y a abrir otra-- sino del par
    // (empresa, persona) en este telefono.
    if (oldVersion < 27) {
      await _crearMarcaDeSincronizacion(db);
    }

    if (oldVersion < 26) {
      await _crearColaDeNovedades(db);
    }

    // v25: el asunto del ticket del que nació la orden (29/10/2026), el título
    // de la tarjeta como en Programación. Aditiva: llega en la próxima
    // sincronización, y hasta entonces la tarjeta usa el tipo de trabajo.
    if (oldVersion < 25) {
      final List<Map<String, Object?>> info =
          await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final Set<String> cols = <String>{
        for (final Map<String, Object?> c in info) c['name'].toString(),
      };
      if (cols.isNotEmpty && !cols.contains('asunto')) {
        await db.execute('ALTER TABLE local_ordenes ADD COLUMN asunto TEXT;');
      }
    }

    // v22: los pedidos de material a bodega, encolados.
    //
    // Tabla propia y no la cola de movimientos, por la misma razón por la que
    // el backend tiene un modelo aparte: un movimiento ES UN HECHO QUE YA
    // OCURRIO en la calle, y un pedido es que todavía no pasó nada. Compartir
    // la cola le pediría al saldo contar material que nadie entregó.
    if (oldVersion < 22) {
      await _crearColaDePedidos(db);
    }

    // v21: a quién más llamar si el cliente no está.
    //
    // Va en su propio bloque y no en el de la v8: un teléfono que ya está en
    // v20 nunca vuelve a entrar ahí, y las columnas nuevas no aparecerían. Es
    // el tipo de error que no da error — la columna falta, el `insert` la
    // ignora, y el dato simplemente nunca se ve.
    if (oldVersion < 21) {
      final List<Map<String, Object?>> info =
          await db.rawQuery('PRAGMA table_info(local_ordenes);');
      final Set<String> cols =
          info.map((Map<String, Object?> c) => c['name'] as String).toSet();
      for (final String col in <String>[
        'contacto_alterno_nombre',
        'contacto_alterno_telefono',
      ]) {
        if (!cols.contains(col)) {
          await db.execute('ALTER TABLE local_ordenes ADD COLUMN $col TEXT;');
        }
      }
    }

    // v20: las visitas anteriores al mismo servicio, espejadas.
    //
    // Se guarda PORQUE el técnico la necesita justo donde no hay señal: parado
    // en la puerta, con el cliente diciéndole «ya llamé tres veces». Bajarla
    // sólo en vivo la volvería inútil en el único momento en que se usa.
    if (oldVersion < 20) {
      await _crearTablaDeHistorialDeServicio(db);
    }

    // v18: la foto que pertenece a un reporte de la bitacora.
    //
    // Columnas nuevas sobre la cola que ya existia, no una cola aparte: es el
    // mismo hecho --un archivo que tiene que subir-- y duplicar la maquinaria de
    // reintentos, firmas y confirmacion para un caso serian dos lugares donde
    // arreglar el mismo defecto.
    if (oldVersion < 18) {
      // La lista VACIA significa que la tabla no existe todavia, no que no tenga
      // columnas -- una base de la v6 no la tiene. Sin esta distincion el ALTER
      // muere al abrir, que es el camino por el que actualizar la aplicacion le
      // borra la jornada a un tecnico. Ya paso una vez en la v13 y lo cazo
      // `migracion_v7_test`; volvio a cazarlo aca. Cuando la tabla se cree mas
      // adelante nace con las dos columnas: estan en el CREATE TABLE.
      final info = await db.rawQuery('PRAGMA table_info(cola_evidencias);');
      final columnas = info.map((f) => f['name'] as String).toSet();
      if (info.isNotEmpty && !columnas.contains('reporte_local_id')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN reporte_local_id TEXT;',
        );
      }
      if (info.isNotEmpty && !columnas.contains('evento_id')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN evento_id TEXT;',
        );
      }
    }

    // v9: materiales. Aditiva y sin tocar nada de lo anterior -- un telefono
    // con media jornada sin subir no puede perderla por actualizar la app.
    if (oldVersion < 9) {
      await _crearTablasDeMateriales(db);
    }

    // v11: el ultimo estado de jornada que dijo el servidor, para poder
    // mostrarlo sin senal. Es un espejo: se reemplaza entero en cada
    // sincronizacion y nunca se edita desde el telefono.
    if (oldVersion < 11) {
      await _crearTablaDeJornada(db);
    }

    // v12: las diferencias que el tecnico explica, y el cierre que afirma.
    // Las dos cosas pueden ocurrir sin senal: la jornada termina en la calle,
    // no cuando el telefono encuentra red.
    if (oldVersion < 12) {
      await _crearTablaDeIncidencias(db);
      final info = await db.rawQuery('PRAGMA table_info(local_jornada);');
      final cols = info.map((c) => c['name'] as String).toSet();
      if (!cols.contains('cierre_local_en')) {
        await db.execute(
          'ALTER TABLE local_jornada ADD COLUMN cierre_local_en INTEGER;',
        );
      }
      if (!cols.contains('cierre_clave')) {
        await db.execute(
          'ALTER TABLE local_jornada ADD COLUMN cierre_clave TEXT;',
        );
      }
    }

    // v13: cuando se tomo la foto, no cuando llego al servidor.
    //
    // El backend esperaba `capturada_en_cliente` desde siempre y la aplicacion
    // no la mandaba nunca: la columna existia del otro lado y quedaba vacia en
    // todas las filas. Una foto sin hora prueba que alguien subio una foto;
    // con hora prueba que se tomo ANTES de subirla, que es lo que se discute
    // cuando alguien la revisa meses despues.
    //
    // Nula en lo ya encolado, a proposito: de esas fotos no se sabe cuando se
    // tomaron, y escribirles la hora de la migracion seria inventar el dato
    // que esto viene a registrar.
    if (oldVersion < 13) {
      // `infoEv` vacio significa que la tabla NO EXISTE, no que no tenga
      // columnas. Sin esa distincion, una base vieja sin `cola_evidencias`
      // entraba al ALTER y la actualizacion moria al abrir -- o sea, el
      // camino por el que actualizar la aplicacion le borra la jornada a un
      // tecnico. Lo cazo `migracion_v7_test`, que simula justo esa base.
      //
      // Cuando la tabla se cree mas adelante, nace con la columna: esta en el
      // CREATE TABLE.
      final infoEv = await db.rawQuery('PRAGMA table_info(cola_evidencias);');
      final colsEv = infoEv.map((c) => c['name'] as String).toSet();
      if (infoEv.isNotEmpty && !colsEv.contains('capturada_en')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN capturada_en INTEGER;',
        );
      }
    }

    // v14: donde se tomo, con que equipo, y -- cuando no se pudo saber -- por
    // que no. Un `metadatos_captura` vacio es ambiguo: no distingue un sotano
    // sin senal de un permiso negado ni de una version que ni lo intentaba.
    //
    // Misma guarda que v13, por la misma razon: `table_info` vacio significa
    // que la tabla no existe.
    if (oldVersion < 14) {
      final infoEv = await db.rawQuery('PRAGMA table_info(cola_evidencias);');
      final colsEv = infoEv.map((c) => c['name'] as String).toSet();
      if (infoEv.isNotEmpty && !colsEv.contains('metadatos_captura_json')) {
        await db.execute(
          'ALTER TABLE cola_evidencias '
          'ADD COLUMN metadatos_captura_json TEXT;',
        );
      }
    }

    // v10: el motivo que escribe el tecnico cuando usa mas de lo habitual, y
    // la regla que el servidor manda con cada material para poder avisarlo
    // sin senal.
    if (oldVersion < 10) {
      final infoMovimientos = await db.rawQuery(
        'PRAGMA table_info(cola_movimientos_material);',
      );
      final cols = infoMovimientos.map((c) => c['name'] as String).toSet();
      if (!cols.contains('motivo_tecnico')) {
        await db.execute(
          'ALTER TABLE cola_movimientos_material ADD COLUMN motivo_tecnico TEXT;',
        );
      }
      final infoKit = await db.rawQuery('PRAGMA table_info(local_kit);');
      final colsKit = infoKit.map((c) => c['name'] as String).toSet();
      if (!colsKit.contains('regla_json')) {
        await db.execute('ALTER TABLE local_kit ADD COLUMN regla_json TEXT;');
      }
    }

    final infoEvidencias = await db.rawQuery(
      'PRAGMA table_info(cola_evidencias);',
    );
    final colsEvidencias = infoEvidencias
        .map((c) => c['name'] as String)
        .toSet();

    if (oldVersion < 2 && !colsEvidencias.contains('upload_headers_json')) {
      await db.execute(
        'ALTER TABLE cola_evidencias ADD COLUMN upload_headers_json TEXT;',
      );
    }
    if (oldVersion < 3) {
      if (!colsEvidencias.contains('upload_method')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN upload_method TEXT;',
        );
      }
      if (!colsEvidencias.contains('upload_requiere_auth')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN upload_requiere_auth INTEGER;',
        );
      }
    }
    if (oldVersion < 4) {
      if (!colsEvidencias.contains('registro_idempotency_key')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN registro_idempotency_key TEXT;',
        );
      }
      if (!colsEvidencias.contains('confirmacion_idempotency_key')) {
        await db.execute(
          'ALTER TABLE cola_evidencias ADD COLUMN confirmacion_idempotency_key TEXT;',
        );
      }
      await db.execute(
        'UPDATE cola_evidencias SET registro_idempotency_key = id WHERE registro_idempotency_key IS NULL;',
      );
    }
    if (oldVersion < 5) {
      final infoMutaciones = await db.rawQuery(
        'PRAGMA table_info(cola_mutaciones);',
      );
      final colsMutaciones = infoMutaciones
          .map((c) => c['name'] as String)
          .toSet();
      if (!colsMutaciones.contains('next_attempt_at')) {
        await db.execute(
          'ALTER TABLE cola_mutaciones ADD COLUMN next_attempt_at INTEGER NOT NULL DEFAULT 0;',
        );
      }
    }

    if (oldVersion < 6) {
      // Cinco datos que el backend ya entregaba y esta base tiraba al guardar
      // la orden. Se agregan como columnas nuevas y anulables, con el mismo
      // patron que las cuatro migraciones anteriores: nada se recrea, nada se
      // borra, y una orden o una mutacion que ya estaba sigue estando.
      final infoOrdenes = await db.rawQuery(
        'PRAGMA table_info(local_ordenes);',
      );
      final colsOrdenes = infoOrdenes.map((c) => c['name'] as String).toSet();

      const nuevas = <String, String>{
        'estado_validacion': 'TEXT',
        'cliente_lat': 'REAL',
        'cliente_lng': 'REAL',
        'iniciada_en': 'TEXT',
        'completada_campo_en': 'TEXT',
      };

      for (final entrada in nuevas.entries) {
        if (!colsOrdenes.contains(entrada.key)) {
          await db.execute(
            'ALTER TABLE local_ordenes ADD COLUMN ${entrada.key} ${entrada.value};',
          );
        }
      }
    }

    if (oldVersion < 7) {
      // Siete datos que el servidor ya tenia guardados y ningun serializador
      // devolvia (tanda 1 de SPEC/BACKEND_CAMPO_DATOS.md). El mas importante
      // es `correccion_json`: que pidio rehacer el supervisor. Hasta ahora una
      // orden devuelta llegaba sin decir que corregir.
      //
      // Mismo patron aditivo: columnas nuevas y anulables, nada se recrea.
      final infoOrdenes = await db.rawQuery(
        'PRAGMA table_info(local_ordenes);',
      );
      final colsOrdenes = infoOrdenes.map((c) => c['name'] as String).toSet();

      const nuevas = <String, String>{
        'cerrada_en': 'TEXT',
        'vuelta': 'INTEGER',
        'origen_json': 'TEXT',
        'contexto_json': 'TEXT',
        'correccion_json': 'TEXT',
        'pasos_json': 'TEXT',
        'cuadrilla_json': 'TEXT',
      };

      for (final entrada in nuevas.entries) {
        if (!colsOrdenes.contains(entrada.key)) {
          await db.execute(
            'ALTER TABLE local_ordenes ADD COLUMN ${entrada.key} ${entrada.value};',
          );
        }
      }
    }

    if (oldVersion < 8) {
      // Lo que decide la oficina y el tecnico no puede deducir: con que
      // urgencia, en que zona, que franja se le prometio al cliente, cuando
      // vence el compromiso, como se entra al inmueble y que requisitos de
      // seguridad tiene el trabajo (tanda 2).
      //
      // La prioridad y la ventana dejan de ser datos de ejemplo: ahora se
      // pueden usar para ordenar y para avisar, porque vienen del servidor.
      final infoOrdenes = await db.rawQuery(
        'PRAGMA table_info(local_ordenes);',
      );
      final colsOrdenes = infoOrdenes.map((c) => c['name'] as String).toSet();

      const nuevas = <String, String>{
        'prioridad': 'TEXT',
        'zona': 'TEXT',
        'resumen': 'TEXT',
        'ventana_inicio': 'TEXT',
        'ventana_fin': 'TEXT',
        'sla_vence_en': 'TEXT',
        'detalle_acceso': 'TEXT',
        'id_abonado': 'TEXT',
        'requisitos_seguridad_json': 'TEXT',
      };

      for (final entrada in nuevas.entries) {
        if (!colsOrdenes.contains(entrada.key)) {
          await db.execute(
            'ALTER TABLE local_ordenes ADD COLUMN ${entrada.key} ${entrada.value};',
          );
        }
      }
    }
  }

  /// Las dos tablas de materiales, creadas igual desde cero que al migrar.
  ///
  /// Escritas una sola vez porque ya paso: un `CREATE` en `_onCreate` y otro
  /// distinto en `_onUpgrade` dejan dos esquemas parecidos segun por donde
  /// haya entrado cada telefono, y la diferencia solo aparece meses despues
  /// en un aparato que nadie puede reproducir.
  static Future<void> _crearTablasDeMateriales(DatabaseExecutor db) async {
    // Lo que el tecnico tiene a cargo, como se lo entrego el servidor.
    //
    // Es un espejo de lectura: se reescribe con cada sincronizacion y no se
    // edita a mano. Lo que el tecnico hace --gastar, devolver-- vive en la
    // cola, y el saldo que se muestra es este espejo ajustado con lo que la
    // cola todavia no subio. Guardar un saldo ya ajustado haria que un
    // reintento lo descontara dos veces.
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_kit (
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        codigo TEXT NOT NULL,
        nombre TEXT NOT NULL,
        categoria TEXT,
        clase TEXT NOT NULL,
        unidad TEXT NOT NULL,
        recibido TEXT NOT NULL,
        consumido TEXT NOT NULL,
        devuelto TEXT NOT NULL,
        disponible TEXT NOT NULL,
        series_json TEXT,
        series_instaladas_json TEXT,
        acta TEXT,
        entregado_en TEXT,
        regla_json TEXT,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (codigo, org_id, profile_id)
      )
    ''');

    // Lo que paso en la calle y todavia no subio.
    //
    // `id` ES la clave de idempotencia: el servidor la usa para reconocer un
    // reintento, asi que no puede haber dos ids para el mismo hecho ni un
    // hecho sin id. Tenerlos separados invitaba a regenerar uno al reintentar,
    // que es justo lo que duplica un consumo.
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cola_movimientos_material (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        material_codigo TEXT NOT NULL,
        material_nombre TEXT,
        tipo TEXT NOT NULL,
        cantidad TEXT NOT NULL,
        serie TEXT,
        orden_id TEXT,
        orden_numero INTEGER,
        motivo_tecnico TEXT,
        estado TEXT NOT NULL DEFAULT 'pendiente',
        resultado TEXT,
        motivo TEXT,
        intentos INTEGER NOT NULL DEFAULT 0,
        error_mensaje TEXT,
        next_attempt_at INTEGER NOT NULL DEFAULT 0,
        ocurrido_en TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        confirmado_en INTEGER
      )
    ''');

    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_kit_org_user ON local_kit (org_id, profile_id)',
    );
    // El indice lleva la identidad adelante porque toda consulta de la cola
    // empieza por "lo mio": sin eso, un telefono que acumulo la jornada de
    // dos personas recorre filas ajenas para descartarlas.
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_movimientos_pendientes '
      'ON cola_movimientos_material (org_id, profile_id, estado)',
    );
  }

  /// Las diferencias que el tecnico explico, esperando subir.
  ///
  /// Va en su propia tabla y no en la cola de movimientos porque no es un
  /// movimiento: no mueve material de un lado a otro, explica por que algo no
  /// esta. Mezclarlas obligaria a que cada consulta de la cola supiera
  /// distinguir dos cosas distintas dentro de la misma tabla.
  ///
  /// Comparte, eso si, toda la disciplina: identidad, clave de idempotencia,
  /// estado de envio e intentos.
  static Future<void> _crearTablaDeIncidencias(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cola_incidencias (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        material_codigo TEXT NOT NULL,
        material_nombre TEXT,
        tipo TEXT NOT NULL,
        cantidad TEXT NOT NULL,
        serie TEXT,
        motivo TEXT NOT NULL,
        estado TEXT NOT NULL DEFAULT 'pendiente',
        resultado TEXT,
        error_mensaje TEXT,
        intentos INTEGER NOT NULL DEFAULT 0,
        next_attempt_at INTEGER NOT NULL DEFAULT 0,
        ocurrido_en TEXT NOT NULL,
        created_at INTEGER NOT NULL
      )
    ''');
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_incidencias_pendientes '
      'ON cola_incidencias (org_id, profile_id, estado)',
    );
  }

  /// El espejo de la jornada, tal como lo calculo el servidor.
  ///
  /// Una sola fila por identidad. No se calcula nada aca: la regla del modulo
  /// es que los numeros de la jornada los hace el dominio, y el telefono los
  /// muestra. Guardar un calculo propio abriria la puerta a que la pantalla
  /// diga un numero y el acta diga otro.
  /// El seguimiento de una orden, tal como lo conto el servidor.
  ///
  /// POR QUE SE GUARDA UN JSON Y NO UNA FILA POR EVENTO
  /// --------------------------------------------------
  /// Porque el telefono NO interpreta estos datos: los dibuja. Cada evento trae
  /// su `etiqueta`, su `severidad` y sus `datos` ya resueltos por el backend
  /// --incluido el detalle leido con el esquema que tenia cuando se capturo-- y
  /// partir eso en columnas obligaria a la aplicacion a conocer la forma de cada
  /// tipo de evento. Que es exactamente lo que la decision 7 del objetivo
  /// prohibe: si una regla pertenece al flujo de campo, vive en el backend.
  ///
  /// El dia que haga falta buscar o filtrar eventos en el telefono, ahi si valdra
  /// una tabla por evento. Hoy no hace falta y adelantarla seria inventar
  /// estructura para un uso que nadie pidio.
  ///
  /// ES UN ESPEJO DE LECTURA
  /// -----------------------
  /// Se reemplaza entero con cada sincronizacion y no se edita a mano. Y si la
  /// descarga FALLA, no se toca: quedarse con el seguimiento de hace una hora es
  /// mejor que quedarse sin ninguno, y mucho mejor que mostrar una pantalla vacia
  /// que se lee como "este trabajo no tiene historia".
  static Future<void> _crearTablaDeSeguimiento(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_seguimiento (
        orden_id TEXT NOT NULL,
        org_id TEXT NOT NULL,
        -- La respuesta del servidor, entera y sin interpretar.
        seguimiento_json TEXT NOT NULL,
        -- Cuando se trajo. Es lo que la pantalla muestra como "ultima
        -- sincronizacion", y lo unico honesto que se puede decir de un espejo.
        sincronizado_en INTEGER NOT NULL,
        PRIMARY KEY (orden_id, org_id)
      )
    ''');
  }

  /// Los reportes de seguimiento que todavia no subieron.
  ///
  /// `id` ES LA CLAVE DE IDEMPOTENCIA
  /// -------------------------------
  /// La misma decision que `cola_movimientos_material`, y por el mismo motivo:
  /// tenerlos separados invita a regenerar la clave al reintentar, y eso duplica
  /// el hecho. El servidor reconoce el reintento por esta clave, asi que no puede
  /// haber dos ids para el mismo reporte ni un reporte sin id.
  ///
  /// `capturado_en_dispositivo` SE GUARDA AL ESCRIBIR, NO AL SUBIR
  /// ------------------------------------------------------------
  /// Es la hora en que el tecnico escribio el reporte, que puede ser una hora
  /// antes de que haya señal. Viaja al servidor y queda en la historia.
  ///
  /// Lo que NO hace es producir vencimientos: el seguimiento operativo lo
  /// gobierna la llegada al servidor. Un reporte escrito a las 08:00 y recibido a
  /// las 09:47 deja el trabajo al dia a las 09:47, porque el sistema no sabe si
  /// hubo señal, cobertura o la aplicacion cerrada. Ver la ficha del objetivo.
  /// Que material toco una orden, como lo conto el servidor.
  ///
  /// Otro espejo, y por el mismo motivo que el del seguimiento: el telefono no
  /// interpreta estos datos, los dibuja. El backend ya devuelve los bloques
  /// separados --comprometido, consumido, devuelto, otros-- y partirlos en
  /// columnas obligaria a la aplicacion a conocer la forma de cada uno.
  ///
  /// NO REEMPLAZA AL KIT, Y NO SE MEZCLA CON EL
  /// ------------------------------------------
  /// `local_kit` es lo que el tecnico lleva encima para toda la jornada. Esto es
  /// lo que paso en UN trabajo. Con los mismos 150 m de drop hace cinco
  /// instalaciones, asi que sumar o cruzar las dos cosas diria que en una casa se
  /// usaron 150 m cuando se usaron 37,5.
  /// Lo que la plataforma le notifico a esta persona.
  ///
  /// POR QUE SE ESPEJA Y NO SE PIDE CADA VEZ
  /// ---------------------------------------
  /// Un tecnico que abre la aplicacion en una zona sin señal tiene que poder
  /// leer que le devolvieron un trabajo. Pedirlo a la red en ese momento
  /// devolveria una pantalla vacia, que se lee como «no hay nada» y es falso.
  ///
  /// `leida_en` es LOCAL y se sube: marcar leido sin señal tiene que quedar
  /// marcado, y el servidor lo recibe cuando se pueda. Mientras tanto el
  /// contador no vuelve a subir solo, que es lo que haria creer que llego algo
  /// nuevo.
  static Future<void> _crearTablaDeNotificaciones(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_notificaciones (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        verbo TEXT NOT NULL,
        titulo TEXT NOT NULL,
        enlace TEXT,
        datos_json TEXT,
        creada_en TEXT NOT NULL,
        leida_en TEXT,
        -- Si la marca de leido ya subio. Sin esto, una marca hecha sin señal se
        -- perderia al sincronizar: el servidor la devolveria sin leer y el
        -- contador volveria a subir solo.
        leida_subida INTEGER NOT NULL DEFAULT 0
      )
    ''');
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_notif_persona '
      'ON local_notificaciones (org_id, profile_id, creada_en DESC)',
    );
  }

  static Future<void> _crearTablaDeMaterialesDeOrden(
    DatabaseExecutor db,
  ) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_materiales_orden (
        orden_id TEXT NOT NULL,
        org_id TEXT NOT NULL,
        materiales_json TEXT NOT NULL,
        sincronizado_en INTEGER NOT NULL,
        PRIMARY KEY (orden_id, org_id)
      )
    ''');
  }

  /// Las visitas anteriores al mismo servicio, tal como las devolvió el
  /// servidor.
  ///
  /// Se guarda el JSON entero y no columnas: la app no decide nada sobre este
  /// dato —lo dibuja— y partirlo en columnas obligaría a migrar la base cada vez
  /// que el servidor agregue un campo al resumen de una visita.
  static Future<void> _crearTablaDeHistorialDeServicio(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_historial_servicio (
        orden_id TEXT NOT NULL,
        org_id TEXT NOT NULL,
        historial_json TEXT NOT NULL,
        sincronizado_en INTEGER NOT NULL,
        PRIMARY KEY (orden_id, org_id)
      )
    ''');
  }

  /// Los pedidos de material que todavía no subieron.
  ///
  /// El `id` lo genera el teléfono y viaja como `idempotency_key`: así un
  /// reenvío sin señal es el MISMO pedido. Una clave nueva por intento sería un
  /// identificador único, no una clave idempotente — y bodega creería que hacen
  /// falta cuarenta conectores cuando hacen falta veinte.
  /// Las novedades que avisa el técnico (30/10/2026): «se pinchó la llanta».
  ///
  /// Como los pedidos: la clave de idempotencia es el `id`, generado al
  /// encolarla, y la fila no se borra al subir — el técnico ve lo que avisó.
  /// «Ya seguí» también se encola (`resolver`): sin señal se cierra igual en el
  /// teléfono, y sube cuando haya.
  /// Cuando el servidor contesto por ultima vez (CAMPO-DATA-036).
  ///
  /// UN SOLO INSTANTE, Y ES EL DEL EFECTO. No se escribe al empezar una
  /// pasada ni al terminarla: se escribe en el unico punto donde
  /// `sync_queue_service` ya decidio que el servidor respondio --el mismo
  /// lugar que desde el 28/10/2026 decide si se puede decir «Sincronizado»--.
  /// Si se escribiera antes, diria que hubo contacto cuando no lo hubo, que
  /// es justo la mentira que este dato viene a tapar.
  ///
  /// Milisegundos de epoch: el instante lo pone ESTE telefono con su reloj,
  /// asi que su zona se conoce por construccion y no hay que adivinarla como
  /// en `MomentoLeido`.
  static Future<void> _crearMarcaDeSincronizacion(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_sincronizacion (
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        servidor_contesto_en INTEGER,
        PRIMARY KEY (org_id, profile_id)
      )
    ''');
  }

  /// Con cuantas ordenes arranco cada dia, por (empresa, persona).
  ///
  /// `dia` es la fecha LOCAL del telefono en AAAA-MM-DD, y no una marca de
  /// tiempo: lo que se pregunta es «de que dia es esto», y eso lo contesta un
  /// calendario, no un instante. Guardar epoch obligaria a volver a decidir
  /// la franja horaria en cada lectura.
  /// Si el contrato de una orden va a nombre de OTRA PERSONA (04/12/2026). Se
  /// elige en el paso del contrato, antes de fotografiar la cédula, y el
  /// contrato abre en ese modo con los datos leídos de la foto. Solo vive en
  /// el teléfono: el servidor lo sabe cuando se confirma el contrato.
  static Future<void> _crearTitularDelContrato(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_titular_del_contrato (
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        orden_id TEXT NOT NULL,
        otra_persona INTEGER NOT NULL,
        PRIMARY KEY (org_id, profile_id, orden_id)
      )
    ''');
  }

  Future<bool> titularEsOtraPersona({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    final filas = await db.query('local_titular_del_contrato',
        columns: <String>['otra_persona'],
        where: 'org_id = ? AND profile_id = ? AND orden_id = ?',
        whereArgs: <Object>[orgId, profileId, ordenId],
        limit: 1);
    return filas.isNotEmpty && filas.first['otra_persona'] == 1;
  }

  Future<void> guardarTitularDelContrato({
    required String orgId,
    required String profileId,
    required String ordenId,
    required bool otraPersona,
  }) async {
    final db = await database;
    await db.insert('local_titular_del_contrato', <String, Object?>{
      'org_id': orgId, 'profile_id': profileId, 'orden_id': ordenId,
      'otra_persona': otraPersona ? 1 : 0,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  /// LA ONU QUEDÓ ACTIVADA, y esta pantalla lo vio (06/12/2026). El servidor
  /// lo va a decir en la próxima lectura de la orden; hasta entonces —y sin
  /// señal— el teléfono lo recuerda, para no volver a pedir que la activen.
  /// Nunca la DESmarca: eso solo lo dice el servidor.
  Future<void> marcarOnuActivada({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    await db.update(
      'local_ordenes',
      <String, Object?>{'onu_activada': 1},
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[ordenId, orgId, profileId],
    );
  }

  static Future<void> _crearSelloDelArranque(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_arranque_del_dia (
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        dia TEXT NOT NULL,
        cuantas INTEGER NOT NULL,
        sellado_en INTEGER NOT NULL,
        PRIMARY KEY (org_id, profile_id, dia)
      )
    ''');
  }

  /// Sella con cuantas ordenes tuvo el dia y devuelve el sello vigente.
  ///
  /// `trabajoDelDia` es lo que el llamador puede contar AHORA: las que siguen
  /// abiertas mas las que cerro hoy. No se calcula aca a proposito -- la regla
  /// de que estado cuenta como cerrado vive en `TrabajoVista`, y reescribirla
  /// en SQL seria tenerla en dos lados para que uno se quede viejo.
  ///
  /// EL SELLO SOLO SUBE, Y ESO NO ES PRUDENCIA: ES EL ARREGLO.
  ///
  /// El dato que falta es la fecha de cierre de una orden que se acaba de
  /// cerrar: por unos segundos no esta ni en las abiertas ni en las cerradas
  /// de hoy, asi que `trabajoDelDia` baja en uno. Con `max` eso no importa:
  /// esa orden ya se conto cuando estaba abierta, y el sello se queda con el
  /// valor mas alto que vio en el dia.
  ///
  /// Dos consecuencias, dichas para que nadie las descubra despues:
  ///   * si el despacho le AGREGA una orden a media mañana, el sello sube. Es
  ///     correcto para un denominador: el dia terminó teniendo esa orden.
  ///   * si le QUITAN una (reasignada a otro tecnico), el sello NO baja. El
  ///     avance queda contra el trabajo que efectivamente tuvo.
  ///
  /// Si el telefono se abre por primera vez a media tarde, el sello es lo que
  /// se puede saber en ese momento: no hay forma de reconstruir la mañana de
  /// un telefono que estaba apagado, y inventarla seria el mismo error que
  /// este metodo existe para no repetir.
  Future<int> sellarArranqueDelDia({
    required String orgId,
    required String profileId,
    required int trabajoDelDia,
    DateTime? ahora,
  }) async {
    final db = await database;
    final DateTime cuando = (ahora ?? DateTime.now()).toLocal();
    final String dia = '${cuando.year.toString().padLeft(4, '0')}-'
        '${cuando.month.toString().padLeft(2, '0')}-'
        '${cuando.day.toString().padLeft(2, '0')}';
    final int piso = trabajoDelDia < 0 ? 0 : trabajoDelDia;

    final filas = await db.query(
      'local_arranque_del_dia',
      columns: <String>['cuantas'],
      where: 'org_id = ? AND profile_id = ? AND dia = ?',
      whereArgs: <Object?>[orgId, profileId, dia],
      limit: 1,
    );
    final int sellado = filas.isEmpty ? -1 : (filas.first['cuantas'] as int);
    if (sellado >= piso) {
      return sellado;
    }
    await db.insert('local_arranque_del_dia', <String, Object?>{
      'org_id': orgId,
      'profile_id': profileId,
      'dia': dia,
      'cuantas': piso,
      'sellado_en': cuando.millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
    return piso;
  }

  /// El sello de hoy, o `null` si todavia no se sello ninguno.
  ///
  /// Devuelve `null` y no `0` a proposito: «no se sello» y «arranco con cero»
  /// son dos cosas distintas, y la pantalla las dibuja distinto -- con `null`
  /// no muestra la nota, con `0` diria «arrancó con 0».
  Future<int?> arranqueDelDia({
    required String orgId,
    required String profileId,
    DateTime? ahora,
  }) async {
    final db = await database;
    final DateTime cuando = (ahora ?? DateTime.now()).toLocal();
    final String dia = '${cuando.year.toString().padLeft(4, '0')}-'
        '${cuando.month.toString().padLeft(2, '0')}-'
        '${cuando.day.toString().padLeft(2, '0')}';
    final filas = await db.query(
      'local_arranque_del_dia',
      columns: <String>['cuantas'],
      where: 'org_id = ? AND profile_id = ? AND dia = ?',
      whereArgs: <Object?>[orgId, profileId, dia],
      limit: 1,
    );
    return filas.isEmpty ? null : filas.first['cuantas'] as int;
  }

  static Future<void> _crearColaDeNovedades(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cola_novedades (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        tipo TEXT NOT NULL,
        afecta TEXT NOT NULL,
        texto TEXT,
        -- La hora del teléfono, ISO con zona: es cuando pasó.
        avisada_en TEXT NOT NULL,
        -- pendiente | enviada | fallida
        estado TEXT NOT NULL DEFAULT 'pendiente',
        -- El id que le dio el servidor: hace falta para «Ya seguí».
        servidor_id TEXT,
        -- «Ya seguí»: 1 si el técnico la cerró; `resuelta_subida` cuando el
        -- servidor ya lo sabe.
        resuelta INTEGER NOT NULL DEFAULT 0,
        resuelta_subida INTEGER NOT NULL DEFAULT 0,
        error_mensaje TEXT,
        intentos INTEGER NOT NULL DEFAULT 0,
        next_attempt_at INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
      )
    ''');
  }

  /// Encola una novedad. Sube cuando haya señal.
  Future<void> encolarNovedad({
    required String orgId,
    required String profileId,
    required String id,
    required String tipo,
    required String afecta,
    required String avisadaEn,
    String texto = '',
  }) async {
    final db = await database;
    await db.insert('cola_novedades', <String, Object?>{
      'id': id,
      'org_id': orgId,
      'profile_id': profileId,
      'tipo': tipo,
      'afecta': afecta,
      'texto': texto,
      'avisada_en': avisadaEn,
      'estado': 'pendiente',
      'created_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.ignore);
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_novedades');
  }

  /// Las de esta persona, lo más nuevo primero.
  Future<List<Map<String, dynamic>>> leerNovedades({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.query(
      'cola_novedades',
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[orgId, profileId],
      orderBy: 'created_at DESC',
      limit: 20,
    );
  }

  /// «Ya seguí», en el teléfono. Sube con la cola.
  Future<void> resolverNovedad({
    required String id,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    await db.update(
      'cola_novedades',
      <String, Object?>{'resuelta': 1, 'next_attempt_at': 0},
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_novedades');
  }

  /// Lo que falta subir y ya le toca: la novedad, o su «Ya seguí».
  Future<List<Map<String, dynamic>>> novedadesPendientes({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.query(
      'cola_novedades',
      where: "org_id = ? AND profile_id = ? AND next_attempt_at <= ? AND ("
          "estado = 'pendiente' OR "
          "(estado = 'enviada' AND resuelta = 1 AND resuelta_subida = 0))",
      whereArgs: <Object?>[orgId, profileId, DateTime.now().millisecondsSinceEpoch],
      orderBy: 'created_at ASC',
      limit: 20,
    );
  }

  /// Subió la novedad (y, si ya estaba cerrada, también su «Ya seguí»).
  Future<void> marcarNovedadSubida({
    required String id,
    required String orgId,
    required String profileId,
    String? servidorId,
    bool resueltaSubida = false,
  }) async {
    final db = await database;
    await db.update(
      'cola_novedades',
      <String, Object?>{
        'estado': 'enviada',
        'error_mensaje': null,
        'servidor_id': ?servidorId,
        if (resueltaSubida) 'resuelta_subida': 1,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_novedades');
  }

  /// No subió: se reintenta con retroceso, o queda fallida a la vista.
  Future<void> registrarFalloNovedad({
    required String id,
    required String orgId,
    required String profileId,
    required String errorMensaje,
    required int intentos,
    bool definitivo = false,
    int? nextAttemptAt,
  }) async {
    final db = await database;
    await db.update(
      'cola_novedades',
      <String, Object?>{
        if (definitivo) 'estado': 'fallida',
        'error_mensaje': errorMensaje,
        'intentos': intentos + 1,
        'next_attempt_at': nextAttemptAt ?? 0,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_novedades');
  }

  static Future<void> _crearColaDePedidos(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cola_pedidos_material (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        material_id TEXT NOT NULL,
        -- El nombre se guarda ACA y no se resuelve del catálogo al dibujar: el
        -- técnico tiene que poder ver qué pidió aunque el material se haya dado
        -- de baja después.
        material_nombre TEXT NOT NULL,
        -- Texto y no REAL: «20» tiene que volver a salir «20». Un `double`
        -- devuelve 20.0 y en Colombia el punto separa miles.
        cantidad TEXT NOT NULL,
        motivo TEXT,
        orden_id TEXT,
        -- pendiente | enviado | fallido
        estado TEXT NOT NULL DEFAULT 'pendiente',
        error_mensaje TEXT,
        intentos INTEGER NOT NULL DEFAULT 0,
        -- Espera con retroceso, igual que el resto de la cola: un pedido que el
        -- servidor rechaza por red no puede machacarlo en cada ciclo.
        next_attempt_at INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
      )
    ''');
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_pedidos_pendientes '
      'ON cola_pedidos_material (estado, next_attempt_at)',
    );
  }

  static Future<void> _crearColaDeSeguimiento(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cola_seguimiento (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        orden_id TEXT NOT NULL,
        -- inicio | avance | bloqueo | cierre
        momento TEXT NOT NULL,
        -- Las respuestas del formulario, tal como las dejo el tecnico.
        respuestas_json TEXT NOT NULL,
        -- Solo significan algo en un bloqueo. Son datos de plataforma, no del
        -- esquema del ISP: ver la decision de `requiere_noc` en el CRM.
        requiere_noc INTEGER NOT NULL DEFAULT 0,
        detener INTEGER NOT NULL DEFAULT 1,
        capturado_en_dispositivo TEXT NOT NULL,
        estado TEXT NOT NULL DEFAULT 'pendiente',
        intentos INTEGER NOT NULL DEFAULT 0,
        error_mensaje TEXT,
        -- Los errores por campo que devolvio el servidor, para poder mostrarlos
        -- donde corresponde en vez de un texto suelto arriba.
        errores_json TEXT,
        next_attempt_at INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL,
        confirmado_en INTEGER
      )
    ''');
  }

  static Future<void> _crearTablaDeJornada(DatabaseExecutor db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS local_jornada (
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        estado TEXT NOT NULL,
        resumen_json TEXT NOT NULL,
        detalle_json TEXT,
        series_sin_devolver_json TEXT,
        transferencias_json TEXT,
        motivos_json TEXT,
        puede_cerrar INTEGER NOT NULL DEFAULT 0,
        -- Cuando el tecnico afirmo que termino, aunque no hubiera senal. Es
        -- distinto de `estado`: eso lo dice el servidor cuando valido y
        -- congelo el acta.
        cierre_local_en INTEGER,
        cierre_clave TEXT,
        actualizado_en INTEGER NOT NULL,
        PRIMARY KEY (org_id, profile_id)
      )
    ''');
  }

  Future<void> _onCreate(Database db, int version) async {
    // 1. Tabla de órdenes cacheadas / activas
    await db.execute('''
      CREATE TABLE local_ordenes (
        id TEXT NOT NULL,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        numero INTEGER,
        estado TEXT NOT NULL,
        cliente_nombre TEXT NOT NULL,
        direccion TEXT NOT NULL,
        telefono TEXT,
        tipo_nombre TEXT NOT NULL,
        tipo_codigo TEXT NOT NULL,
        labor TEXT,
        valida_una_persona INTEGER,
        pide_activar_onu INTEGER,
        onu_activada INTEGER,
        material_habitual_json TEXT,
        puntos_de_tv_json TEXT,
        work_type_version_id TEXT,
        schema_version INTEGER NOT NULL DEFAULT 1,
        formulario_campos_json TEXT,
        formulario_evidencias_json TEXT,
        revision INTEGER NOT NULL DEFAULT 0,
        diagnostico_previo_ia TEXT,
        datos_json TEXT,
        fecha_compromiso TEXT,
        estado_validacion TEXT,
        cliente_lat REAL,
        cliente_lng REAL,
        iniciada_en TEXT,
        completada_campo_en TEXT,
        cerrada_en TEXT,
        vuelta INTEGER,
        prioridad TEXT,
        zona TEXT,
        resumen TEXT,
        asunto TEXT,
        ventana_inicio TEXT,
        ventana_fin TEXT,
        sla_vence_en TEXT,
        orden_del_dia INTEGER,
        orden_del_dia_fecha TEXT,
        detalle_acceso TEXT,
        contacto_alterno_nombre TEXT,
        contacto_alterno_telefono TEXT,
        id_abonado TEXT,
        requisitos_seguridad_json TEXT,
        origen_json TEXT,
        contexto_json TEXT,
        correccion_json TEXT,
        pasos_json TEXT,
        cuadrilla_json TEXT,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (id, org_id, profile_id)
      )
    ''');

    // 2. Tabla de datos técnicos editados localmente (dirty)
    await db.execute('''
      CREATE TABLE local_datos_dirty (
        orden_id TEXT NOT NULL,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        campo_clave TEXT NOT NULL,
        valor_json TEXT,
        updated_at INTEGER NOT NULL,
        PRIMARY KEY (orden_id, org_id, profile_id, campo_clave)
      )
    ''');

    // 3. Cola de mutaciones / transiciones
    await db.execute('''
      CREATE TABLE cola_mutaciones (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        orden_id TEXT NOT NULL,
        tipo TEXT NOT NULL,
        payload_json TEXT,
        revision_base INTEGER NOT NULL,
        idempotency_key TEXT NOT NULL,
        estado TEXT NOT NULL DEFAULT 'pendiente',
        error_mensaje TEXT,
        reintentos INTEGER NOT NULL DEFAULT 0,
        next_attempt_at INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
      )
    ''');

    // 4. Cola de evidencias offline
    await db.execute('''
      CREATE TABLE cola_evidencias (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        profile_id TEXT NOT NULL,
        orden_id TEXT NOT NULL,
        requisito_id TEXT NOT NULL,
        archivo_path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        tamano_bytes INTEGER NOT NULL,
        mime_type TEXT NOT NULL,
        subida_estado TEXT NOT NULL DEFAULT 'pendiente_registro',
        signed_upload_url TEXT,
        upload_method TEXT,
        upload_headers_json TEXT,
        upload_requiere_auth INTEGER,
        backend_evidencia_id TEXT,
        error_mensaje TEXT,
        registro_idempotency_key TEXT,
        confirmacion_idempotency_key TEXT,
        capturada_en INTEGER,
        metadatos_captura_json TEXT,
        -- A QUE REPORTE PERTENECE, Y POR QUE SON DOS COLUMNAS
        -- --------------------------------------------------
        -- `reporte_local_id` es la fila de `cola_seguimiento` que la trajo: lo
        -- unico que se sabe cuando se aprieta el obturador, porque el reporte
        -- todavia no subio y el evento del servidor NO EXISTE.
        --
        -- `evento_id` lo escribe la sincronizacion cuando ese reporte sube y el
        -- servidor devuelve su id. Hasta entonces la foto espera: subirla antes
        -- seria colgarla de un evento inexistente.
        --
        -- Las dos vacias = evidencia del checklist, que es como funciono hasta
        -- la Fase 4 y sigue subiendo sin esperar a nadie.
        reporte_local_id TEXT,
        evento_id TEXT,
        created_at INTEGER NOT NULL
      )
    ''');

    await _crearTablasDeMateriales(db);
    await _crearTablaDeSeguimiento(db);
    await _crearColaDeSeguimiento(db);
    await _crearTablaDeMaterialesDeOrden(db);
    await _crearTablaDeNotificaciones(db);
    await _crearTablaDeHistorialDeServicio(db);
    await _crearColaDePedidos(db);
    await _crearColaDeNovedades(db);
    await _crearTablaDeJornada(db);
    await _crearTablaDeIncidencias(db);
    await _crearMarcaDeSincronizacion(db);
    await _crearSelloDelArranque(db);
    await _crearTitularDelContrato(db);

    // Índices para optimizar consultas por tenant/usuario
    await db.execute(
      'CREATE INDEX idx_ordenes_org_user ON local_ordenes (org_id, profile_id)',
    );
    await db.execute(
      'CREATE INDEX idx_mutaciones_orden ON cola_mutaciones (orden_id, estado)',
    );
    await db.execute(
      'CREATE INDEX idx_evidencias_orden ON cola_evidencias (orden_id, subida_estado)',
    );
  }

  // Operaciones atómicas para Órdenes
  Future<void> upsertOrden({
    required String orgId,
    required String profileId,
    required Map<String, dynamic> ordenData,
    FuenteOrden fuente = FuenteOrden.detalle,
  }) async {
    final db = await database;
    final id = ordenData['id'] as String;

    // Soportar schema directo (detalle) o anidado en tipo_trabajo_version
    final schema =
        ordenData['schema'] ??
        ordenData['tipo_trabajo_version']?['esquema'] ??
        ordenData['tipo_trabajo_version']?['formulario'] ??
        {};

    final fields = schema['campos'] ?? [];
    final evidences = schema['evidencias'] ?? [];

    final tipoObj = ordenData['tipo'] ?? ordenData['tipo_trabajo'] ?? {};
    final tipoNombre =
        tipoObj['nombre'] ??
        ordenData['tipo_trabajo_nombre'] ??
        'Instalación FTTH';
    final tipoCodigo =
        tipoObj['codigo'] ?? ordenData['tipo_trabajo_codigo'] ?? 'ftth';
    // Sin valor no se inventa una versión compatible: se marca desconocida.
    final schemaVersion =
        tipoObj['schema_version'] ??
        ordenData['schema_version'] ??
        versionEsquemaDesconocida;

    final estado =
        ordenData['estado_operativo'] ?? ordenData['estado'] ?? 'asignada';

    // Diagnóstico previo IA
    String diagnosticoTexto = '';
    final diag =
        ordenData['diagnostico_previo'] ?? ordenData['diagnostico_previo_ia'];
    if (diag is Map) {
      final partes = [
        if (diag['resumen'] != null) diag['resumen'],
        if (diag['nap_sugerida'] != null) 'NAP: ${diag['nap_sugerida']}',
        if (diag['puerto_sugerido'] != null)
          'Puerto: ${diag['puerto_sugerido']}',
        if (diag['notas'] != null) 'Notas: ${diag['notas']}',
      ];
      diagnosticoTexto = partes.join(' | ');
    } else if (diag != null) {
      diagnosticoTexto = diag.toString();
    }

    final clienteObj = ordenData['cliente'] ?? {};
    // Cuando hay que estar: la hora agendada, la franja prometida al cliente y
    // el vencimiento del compromiso. Son tres cosas distintas.
    final Map<dynamic, dynamic> compromiso =
        (ordenData['compromiso'] as Map?) ?? const <dynamic, dynamic>{};

    // Lo que solo el detalle puede afirmar (CAMPO-D2).
    //
    // El listado no trae formulario, evidencias, diagnóstico, datos técnicos ni
    // la versión del esquema. Guardar un listado como si fuera un detalle
    // dejaba el formulario en `[]`, las fotos requeridas en `[]` y el
    // diagnóstico vacío: un fallo de red de un segundo le borraba al técnico lo
    // que necesitaba para trabajar.
    //
    // La decisión es por **procedencia, no por valor**: un detalle que dice que
    // el formulario está vacío se obedece; un listado no puede decir nada sobre
    // eso, ni siquiera que está vacío. Con una orden nueva que solo llegó por
    // listado, se guarda con lo disponible y sin inventar nada.
    final ricosPrevios = fuente == FuenteOrden.detalle
        ? const <String, Object?>{}
        : (await db.query(
                'local_ordenes',
                columns: <String>[
                  'formulario_campos_json',
                  'formulario_evidencias_json',
                  'diagnostico_previo_ia',
                  'datos_json',
                  'schema_version',
                  // El listado tampoco trae nada de esto: son del detalle.
                  'contexto_json',
                  'correccion_json',
                  'pasos_json',
                  'cuadrilla_json',
                  'requisitos_seguridad_json',
                  // La labor viene en el `tipo` del detalle (13/11/2026).
                  'labor',
                  // Y si la revisa una persona antes de cerrarse (27/11/2026).
                  'valida_una_persona',
                  // Y lo de la ONU antes de enviar (06/12/2026).
                  'pide_activar_onu',
                  'onu_activada',
                  // Y el material que se precarga, y los puntos de TV (26/11/2026).
                  'material_habitual_json',
                  'puntos_de_tv_json',
                ],
                where: 'id = ? AND org_id = ? AND profile_id = ?',
                whereArgs: <Object?>[id, orgId, profileId],
                limit: 1,
              )).firstOrNull ??
              const <String, Object?>{};

    Object? soloDetalle(String columna, Object? valorSiEsDetalle) {
      if (fuente == FuenteOrden.detalle) return valorSiEsDetalle;
      return ricosPrevios[columna] ?? valorSiEsDetalle;
    }

    // Los cinco campos que el backend entrega y antes se descartaban.
    //
    // Este upsert reemplaza la fila entera, así que lo que no se escriba se
    // pierde. Y el payload no siempre es el mismo: cuando la llamada al detalle
    // falla se guarda lo que trajo el listado, que no incluye
    // `completada_campo_en`. Para que una sincronización a medias no borre un
    // dato que ya estaba, la clave ausente conserva el valor guardado; una
    // clave presente —aunque venga en null— sí manda, porque ahí el servidor
    // está diciendo algo.
    final previas = await db.query(
      'local_ordenes',
      columns: <String>[
        'estado_validacion',
        'cliente_lat',
        'cliente_lng',
        'iniciada_en',
        'completada_campo_en',
        'cerrada_en',
        'vuelta',
        'origen_json',
        'prioridad',
        'zona',
        'resumen',
        'asunto',
        'ventana_inicio',
        'ventana_fin',
        'sla_vence_en',
        'orden_del_dia',
        'orden_del_dia_fecha',
        'detalle_acceso',
        'contacto_alterno_nombre',
        'contacto_alterno_telefono',
        'id_abonado',
        'requisitos_seguridad_json',
      ],
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
      limit: 1,
    );
    final anterior = previas.isEmpty
        ? const <String, Object?>{}
        : previas.first;

    Object? conservando(
      Map<dynamic, dynamic> origen,
      String clave,
      String columna,
    ) {
      if (origen.containsKey(clave)) return origen[clave];
      return anterior[columna];
    }

    await db.insert('local_ordenes', {
      'id': id,
      'org_id': orgId,
      'profile_id': profileId,
      'numero': ordenData['numero'] ?? 0,
      'estado': estado,
      'cliente_nombre':
          clienteObj['nombre'] ?? ordenData['cliente_nombre'] ?? 'Sin cliente',
      'direccion':
          clienteObj['direccion'] ?? ordenData['direccion'] ?? 'Sin dirección',
      'telefono': clienteObj['telefono'] ?? ordenData['telefono'] ?? '',
      'tipo_nombre': tipoNombre,
      'tipo_codigo': tipoCodigo,
      'labor': soloDetalle('labor', tipoObj['labor']?.toString()),
      //  Un servidor de antes no lo manda: queda nulo y la app usa la labor.
      'valida_una_persona': soloDetalle(
        'valida_una_persona',
        tipoObj['valida_una_persona'] is bool
            ? (tipoObj['valida_una_persona'] == true ? 1 : 0)
            : null,
      ),
      //  LA ONU ANTES DE ENVIAR (06/12/2026). Un servidor de antes no lo
      //  manda: queda nulo y la app no lo exige.
      'pide_activar_onu': soloDetalle(
        'pide_activar_onu',
        tipoObj['pide_activar_onu'] is bool
            ? (tipoObj['pide_activar_onu'] == true ? 1 : 0)
            : null,
      ),
      'onu_activada': soloDetalle(
        'onu_activada',
        tipoObj['onu_activada'] is bool ? (tipoObj['onu_activada'] == true ? 1 : 0) : null,
      ),
      'material_habitual_json': soloDetalle(
        'material_habitual_json',
        tipoObj['material_habitual'] == null
            ? null
            : jsonEncode(tipoObj['material_habitual']),
      ),
      //  Nulo es «este trabajo no lleva TV», y así se guarda: no se deja el
      //  de antes por no venir.
      'puntos_de_tv_json': soloDetalle(
        'puntos_de_tv_json',
        tipoObj.containsKey('puntos_de_tv') && tipoObj['puntos_de_tv'] != null
            ? jsonEncode(tipoObj['puntos_de_tv'])
            : null,
      ),
      'work_type_version_id': ordenData['work_type_version_id']?.toString(),
      // La version del esquema decide si la orden se puede trabajar con esta
      // version de la aplicacion. El listado no la trae, y caer al 1 por
      // defecto desbloquearia una orden que tiene que quedar bloqueada.
      'schema_version': soloDetalle('schema_version', schemaVersion),
      'formulario_campos_json': soloDetalle(
        'formulario_campos_json',
        jsonEncode(fields),
      ),
      'formulario_evidencias_json': soloDetalle(
        'formulario_evidencias_json',
        jsonEncode(evidences),
      ),
      'revision': ordenData['revision'] ?? 1,
      'diagnostico_previo_ia': soloDetalle(
        'diagnostico_previo_ia',
        diagnosticoTexto,
      ),
      'datos_json': soloDetalle(
        'datos_json',
        jsonEncode(ordenData['datos'] ?? {}),
      ),
      'fecha_compromiso':
          ordenData['programada_para']?.toString() ??
          compromiso['programada_para']?.toString() ??
          ordenData['fecha_compromiso']?.toString(),
      // Estado de la máquina de validación. Se guarda tal cual llega y no
      // toca `estado`: son dos máquinas distintas, y una orden puede estar
      // completada en campo y devuelta al mismo tiempo.
      'estado_validacion': conservando(
        ordenData,
        'estado_validacion',
        'estado_validacion',
      )?.toString(),
      // Coordenadas del cliente. Se guardan como vienen; puede existir una
      // sin la otra.
      'cliente_lat': _comoDecimal(
        conservando(clienteObj, 'lat', 'cliente_lat'),
      ),
      'cliente_lng': _comoDecimal(
        conservando(clienteObj, 'lng', 'cliente_lng'),
      ),
      // Marcas de tiempo del servidor. No se regeneran con la hora del
      // teléfono: dicen cuándo pasó algo allá, no cuándo sincronizamos acá.
      'iniciada_en': conservando(
        ordenData,
        'iniciada_en',
        'iniciada_en',
      )?.toString(),
      'completada_campo_en': conservando(
        ordenData,
        'completada_campo_en',
        'completada_campo_en',
      )?.toString(),
      'cerrada_en': conservando(
        ordenData,
        'cerrada_en',
        'cerrada_en',
      )?.toString(),
      // Lo que decide la oficina. Viene en las dos respuestas.
      'prioridad': conservando(ordenData, 'prioridad', 'prioridad')?.toString(),
      'zona': conservando(ordenData, 'zona', 'zona')?.toString(),
      'resumen': conservando(ordenData, 'resumen', 'resumen')?.toString(),
      // El asunto del ticket, sin el cliente que trae pegado (29/10/2026).
      'asunto': conservando(ordenData, 'asunto', 'asunto')?.toString(),
      'ventana_inicio': conservando(
        compromiso,
        'ventana_inicio',
        'ventana_inicio',
      )?.toString(),
      'ventana_fin': conservando(
        compromiso,
        'ventana_fin',
        'ventana_fin',
      )?.toString(),
      'sla_vence_en': conservando(
        compromiso,
        'sla_vence_en',
        'sla_vence_en',
      )?.toString(),
      // El lugar que le dio el Supervisor en el día de su cuadrilla
      // (29/10/2026), con el día al que se refiere.
      'orden_del_dia': conservando(compromiso, 'orden_del_dia', 'orden_del_dia'),
      'orden_del_dia_fecha': conservando(
        compromiso,
        'orden_del_dia_fecha',
        'orden_del_dia_fecha',
      )?.toString(),
      'detalle_acceso': conservando(
        clienteObj,
        'detalle_acceso',
        'detalle_acceso',
      )?.toString(),
      'contacto_alterno_nombre': conservando(
        clienteObj,
        'contacto_alterno_nombre',
        'contacto_alterno_nombre',
      )?.toString(),
      'contacto_alterno_telefono': conservando(
        clienteObj,
        'contacto_alterno_telefono',
        'contacto_alterno_telefono',
      )?.toString(),
      'id_abonado': conservando(
        clienteObj,
        'id_abonado',
        'id_abonado',
      )?.toString(),
      // Los requisitos de seguridad solo los dice el detalle.
      'requisitos_seguridad_json': soloDetalle(
        'requisitos_seguridad_json',
        ordenData['requisitos_seguridad'] == null
            ? null
            : jsonEncode(ordenData['requisitos_seguridad']),
      ),
      // En que vuelta de validacion va la orden. Viene en las dos respuestas.
      'vuelta': _comoEntero(conservando(ordenData, 'vuelta', 'vuelta')),
      // De que ticket nacio la orden. Tambien viene en las dos.
      'origen_json': ordenData.containsKey('origen')
          ? jsonEncode(ordenData['origen'])
          : anterior['origen_json'],
      // Lo que solo dice el detalle: el snapshot tecnico congelado al
      // despachar, que pidio rehacer el supervisor, el procedimiento del
      // tipo de trabajo y quienes van al trabajo.
      'contexto_json': soloDetalle(
        'contexto_json',
        ordenData['contexto'] == null
            ? null
            : jsonEncode(ordenData['contexto']),
      ),
      'correccion_json': soloDetalle(
        'correccion_json',
        ordenData['correccion'] == null
            ? null
            : jsonEncode(ordenData['correccion']),
      ),
      'pasos_json': soloDetalle(
        'pasos_json',
        tipoObj['pasos'] == null ? null : jsonEncode(tipoObj['pasos']),
      ),
      'cuadrilla_json': soloDetalle(
        'cuadrilla_json',
        ordenData['cuadrilla'] == null
            ? null
            : jsonEncode(ordenData['cuadrilla']),
      ),
      'updated_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  /// La vuelta puede llegar como número o como texto según el serializador.
  static int? _comoEntero(Object? valor) {
    if (valor == null) return null;
    if (valor is int) return valor;
    if (valor is num) return valor.toInt();
    return int.tryParse(valor.toString());
  }

  /// Una coordenada puede llegar como número o como texto según el serializador.
  static double? _comoDecimal(Object? valor) {
    if (valor == null) return null;
    if (valor is num) return valor.toDouble();
    return double.tryParse(valor.toString());
  }

  Future<List<Map<String, dynamic>>> getOrdenes({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.query(
      'local_ordenes',
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: [orgId, profileId],
      orderBy: 'numero ASC',
    );
  }

  Future<Map<String, dynamic>?> getOrden({
    required String orgId,
    required String profileId,
    required String id,
  }) async {
    final db = await database;
    final results = await db.query(
      'local_ordenes',
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [id, orgId, profileId],
      limit: 1,
    );
    if (results.isEmpty) return null;
    return results.first;
  }

  // Operaciones atómicas de guardado de datos (por tecla)
  Future<void> saveDatoCampo({
    required String orgId,
    required String profileId,
    required String ordenId,
    required String campoClave,
    required dynamic valor,
  }) async {
    final db = await database;
    await db.insert('local_datos_dirty', {
      'orden_id': ordenId,
      'org_id': orgId,
      'profile_id': profileId,
      'campo_clave': campoClave,
      'valor_json': jsonEncode(valor),
      'updated_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'local_datos_dirty',
    );
  }

  /// Varias respuestas en UNA transacción (01/12/2026): la sincronización lee
  /// todas o ninguna. Ver `FuenteDeEjecucion.guardarCampos`.
  Future<void> saveDatosCampos({
    required String orgId,
    required String profileId,
    required String ordenId,
    required Map<String, dynamic> valores,
  }) async {
    if (valores.isEmpty) return;
    final db = await database;
    final int ahora = DateTime.now().millisecondsSinceEpoch;
    await db.transaction((Transaction txn) async {
      for (final MapEntry<String, dynamic> e in valores.entries) {
        await txn.insert('local_datos_dirty', {
          'orden_id': ordenId,
          'org_id': orgId,
          'profile_id': profileId,
          'campo_clave': e.key,
          'valor_json': jsonEncode(e.value),
          'updated_at': ahora,
        }, conflictAlgorithm: ConflictAlgorithm.replace);
      }
    });
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'local_datos_dirty',
    );
  }

  Future<Map<String, dynamic>> getMergedDatosOrden({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    // 1. Obtener datos base
    final orden = await getOrden(
      orgId: orgId,
      profileId: profileId,
      id: ordenId,
    );
    Map<String, dynamic> datos = {};
    if (orden != null && orden['datos_json'] != null) {
      try {
        datos = Map<String, dynamic>.from(jsonDecode(orden['datos_json']));
      } catch (_) {}
    }

    // 2. Sobrescribir con dirty locales
    final dirtyList = await db.query(
      'local_datos_dirty',
      where: 'orden_id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [ordenId, orgId, profileId],
    );

    for (final row in dirtyList) {
      final key = row['campo_clave'] as String;
      final valStr = row['valor_json'] as String?;
      if (valStr != null) {
        try {
          datos[key] = jsonDecode(valStr);
        } catch (_) {
          datos[key] = valStr;
        }
      }
    }

    return datos;
  }

  Future<Map<String, dynamic>> getDirtyDatosForSync({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    final dirtyList = await db.query(
      'local_datos_dirty',
      where: 'orden_id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [ordenId, orgId, profileId],
    );

    final Map<String, dynamic> dirty = {};
    for (final row in dirtyList) {
      final key = row['campo_clave'] as String;
      final valStr = row['valor_json'] as String?;
      if (valStr != null) {
        try {
          dirty[key] = jsonDecode(valStr);
        } catch (_) {
          dirty[key] = valStr;
        }
      }
    }
    return dirty;
  }

  Future<void> clearDirtyDatos({
    required String orgId,
    required String profileId,
    required String ordenId,
    required List<String> claves,
  }) async {
    final db = await database;
    final placeholders = List.filled(claves.length, '?').join(',');
    await db.delete(
      'local_datos_dirty',
      where:
          'orden_id = ? AND org_id = ? AND profile_id = ? AND campo_clave IN ($placeholders)',
      whereArgs: [ordenId, orgId, profileId, ...claves],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'local_datos_dirty',
    );
  }

  // Transición offline atómica: guarda estado local + encola mutación en una sola transacción
  Future<void> transicionarEstadoLocal({
    required String orgId,
    required String profileId,
    required String ordenId,
    required String nuevoEstadoLocal,
    required String tipoAccion, // iniciar, en_camino, suspender, completar
    required int revisionBase,
    required String idempotencyKey,
    Map<String, dynamic>? payload,
  }) async {
    final db = await database;
    await db.transaction((txn) async {
      // 1. Actualizar orden local
      await txn.update(
        'local_ordenes',
        {
          'estado': nuevoEstadoLocal,
          'updated_at': DateTime.now().millisecondsSinceEpoch,
        },
        where: 'id = ? AND org_id = ? AND profile_id = ?',
        whereArgs: [ordenId, orgId, profileId],
      );

      // 2. Encolar mutación
      await txn.insert('cola_mutaciones', {
        'id': idempotencyKey,
        'org_id': orgId,
        'profile_id': profileId,
        'orden_id': ordenId,
        'tipo': tipoAccion,
        'payload_json': payload != null ? jsonEncode(payload) : null,
        'revision_base': revisionBase,
        'idempotency_key': idempotencyKey,
        'estado': 'pendiente',
        'created_at': DateTime.now().millisecondsSinceEpoch,
      }, conflictAlgorithm: ConflictAlgorithm.replace);
    });
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_mutaciones');
  }

  // Cola de evidencias
  Future<void> encolarEvidencia({
    required String id,
    required String orgId,
    required String profileId,
    required String ordenId,
    required String requisitoId,
    required String archivoPath,
    required String sha256,
    required int tamanoBytes,
    required String mimeType,
    String? registroIdempotencyKey,
    String? confirmacionIdempotencyKey,
    DateTime? capturadaEn,
    Map<String, dynamic>? metadatosCaptura,
    String? reporteLocalId,
  }) async {
    final db = await database;
    final regKey = registroIdempotencyKey ?? const Uuid().v4();
    final confKey = confirmacionIdempotencyKey ?? const Uuid().v4();
    await db.insert('cola_evidencias', {
      'id': id,
      'org_id': orgId,
      'profile_id': profileId,
      'orden_id': ordenId,
      'requisito_id': requisitoId,
      'archivo_path': archivoPath,
      'sha256': sha256,
      'tamano_bytes': tamanoBytes,
      'mime_type': mimeType,
      'subida_estado': 'pendiente_registro',
      'registro_idempotency_key': regKey,
      'confirmacion_idempotency_key': confKey,
      // Sin valor explicito se usa el momento de encolar. No es un relleno:
      // entre apretar el obturador y encolar hay una copia de archivo y un
      // sha256 -- decimas de segundo. Quien conoce el instante exacto lo
      // pasa igual, porque decimas gratis son decimas.
      'capturada_en': (capturadaEn ?? DateTime.now()).millisecondsSinceEpoch,
      // Nulo cuando no se intento; un objeto con `ubicacion_motivo` cuando
      // se intento y no se pudo. No son lo mismo y la fila los distingue.
      'metadatos_captura_json': metadatosCaptura == null
          ? null
          : jsonEncode(metadatosCaptura),
      'reporte_local_id': reporteLocalId,
      'created_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_evidencias');
  }

  Future<List<Map<String, dynamic>>> getEvidenciasOrden({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    return await db.query(
      'cola_evidencias',
      where: 'orden_id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [ordenId, orgId, profileId],
    );
  }

  Future<List<Map<String, dynamic>>> getMutacionesPendientes({
    required String orgId,
    required String profileId,
    int? soloListasHasta,
  }) async {
    final db = await database;
    if (soloListasHasta != null) {
      return await db.query(
        'cola_mutaciones',
        where: 'org_id = ? AND profile_id = ? AND estado = ? AND next_attempt_at <= ?',
        whereArgs: [orgId, profileId, 'pendiente', soloListasHasta],
        orderBy: 'created_at ASC',
      );
    }
    return await db.query(
      'cola_mutaciones',
      where: 'org_id = ? AND profile_id = ? AND estado = ?',
      whereArgs: [orgId, profileId, 'pendiente'],
      orderBy: 'created_at ASC',
    );
  }

  Future<void> registrarFalloMutacion({
    required String id,
    required String orgId,
    required String profileId,
    required int nextAttemptAt,
    String? errorMensaje,
  }) async {
    final db = await database;
    await db.rawUpdate(
      '''
      UPDATE cola_mutaciones
      SET reintentos = reintentos + 1,
          next_attempt_at = ?,
          error_mensaje = ?,
          estado = 'pendiente'
      WHERE id = ? AND org_id = ? AND profile_id = ?
    ''',
      [nextAttemptAt, errorMensaje, id, orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_mutaciones');
  }

  /// Deja escrito que el servidor contesto en [cuando].
  ///
  /// Sobrescribe: lo que interesa es la ULTIMA vez, no el historial.
  Future<void> marcarServidorContesto({
    required String orgId,
    required String profileId,
    required DateTime cuando,
  }) async {
    final db = await database;
    await db.insert(
      'local_sincronizacion',
      <String, Object?>{
        'org_id': orgId,
        'profile_id': profileId,
        'servidor_contesto_en': cuando.millisecondsSinceEpoch,
      },
      conflictAlgorithm: ConflictAlgorithm.replace,
    );
  }

  /// La ultima vez que el servidor contesto, o `null` si nunca contesto.
  ///
  /// `null` NO es un error ni un cero: es «todavia no se sabe», y quien lo
  /// muestre tiene que escribir algo distinto en vez de inventar una hora.
  Future<DateTime?> servidorContestoEn({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final List<Map<String, Object?>> filas = await db.query(
      'local_sincronizacion',
      columns: <String>['servidor_contesto_en'],
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[orgId, profileId],
      limit: 1,
    );
    if (filas.isEmpty) return null;
    final Object? ms = filas.first['servidor_contesto_en'];
    if (ms is! int) return null;
    return DateTime.fromMillisecondsSinceEpoch(ms);
  }

  Future<Map<String, int>> getSyncCounts({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;

    final mutPendList = await db.rawQuery(
      "SELECT COUNT(*) as c FROM cola_mutaciones WHERE org_id = ? AND profile_id = ? AND estado = 'pendiente'",
      [orgId, profileId],
    );
    final mutPend =
        (mutPendList.isNotEmpty ? mutPendList.first['c'] as int? : 0) ?? 0;

    final mutConfList = await db.rawQuery(
      "SELECT COUNT(*) as c FROM cola_mutaciones WHERE org_id = ? AND profile_id = ? AND estado IN ('conflicto', 'error_validacion')",
      [orgId, profileId],
    );
    final mutConf =
        (mutConfList.isNotEmpty ? mutConfList.first['c'] as int? : 0) ?? 0;

    final evPendList = await db.rawQuery(
      "SELECT COUNT(*) as c FROM cola_evidencias WHERE org_id = ? AND profile_id = ? AND subida_estado != 'confirmada'",
      [orgId, profileId],
    );
    final evPend =
        (evPendList.isNotEmpty ? evPendList.first['c'] as int? : 0) ?? 0;

    final dirtyList = await db.rawQuery(
      "SELECT COUNT(DISTINCT campo_clave) as c FROM local_datos_dirty WHERE org_id = ? AND profile_id = ?",
      [orgId, profileId],
    );
    final dirtyCount =
        (dirtyList.isNotEmpty ? dirtyList.first['c'] as int? : 0) ?? 0;

    // LA CUARTA COLA, QUE FALTABA.
    //
    // `cola_seguimiento` --los reportes de inicio, avance, bloqueo y cierre--
    // se sincroniza igual que las otras (`sync_queue_service` la procesa y la
    // marca subida), pero no entraba en esta cuenta. Resultado medido el
    // 06/10/2026: la pastilla del encabezado podia decir «Sincronizado»
    // mientras habia reportes esperando dentro de la orden, y el técnico veia
    // las dos frases a la vez sin forma de saber cual creer.
    //
    // Una cola que se sube y no se cuenta es peor que una que no se sube: la
    // segunda al menos se nota.
    final segPendList = await db.rawQuery(
      "SELECT COUNT(*) as c FROM cola_seguimiento "
      "WHERE org_id = ? AND profile_id = ? AND estado = 'pendiente'",
      [orgId, profileId],
    );
    final segPend =
        (segPendList.isNotEmpty ? segPendList.first['c'] as int? : 0) ?? 0;

    return {
      'mutaciones_pendientes': mutPend,
      'mutaciones_conflicto': mutConf,
      'evidencias_pendientes': evPend,
      'seguimientos_pendientes': segPend,
      'datos_dirty': dirtyCount,
      'total_pendientes':
          mutPend + evPend + segPend + (dirtyCount > 0 ? 1 : 0),
    };
  }

  Future<List<Map<String, dynamic>>> getEvidenciasPendientes({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.query(
      'cola_evidencias',
      // La ultima condicion es la de la Fase 4: una foto atada a un reporte que
      // todavia no subio NO se intenta. Su evento no existe en el servidor, asi
      // que el registro fallaria con 400 y la fila se gastaria reintentos contra
      // algo que va a existir en unos segundos.
      where:
          'org_id = ? AND profile_id = ? AND subida_estado != ? '
          'AND (reporte_local_id IS NULL OR evento_id IS NOT NULL)',
      whereArgs: [orgId, profileId, 'confirmada'],
      orderBy: 'created_at ASC',
    );
  }

  /// Cuántas fotos lleva cada requisito de un borrador, leídas del disco.
  ///
  /// POR QUE ESTO NO PUEDE SER UN CONTADOR EN MEMORIA
  /// -----------------------------------------------
  /// Abrir la cámara en Android puede destruir la pantalla que la abrió: al
  /// volver, Flutter la reconstruye y cualquier `setState` anterior se perdió.
  /// Medido en el emulador el 02/10/2026 — la foto estaba encolada y la hoja
  /// decía «todavía no hay foto».
  ///
  /// Si el contador viviera en memoria, el técnico sacaría la foto de nuevo; y
  /// si además el borrador fuera un id al azar, la primera quedaría huérfana:
  /// nunca subiría —no tiene evento— y nunca se descartaría —nadie recuerda su
  /// id—. Por eso el borrador se deriva de la orden y el momento, y la cuenta
  /// sale de acá.
  Future<Map<String, int>> fotosPorRequisitoDeBorrador({
    required String borradorId,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final filas = await db.rawQuery(
      'SELECT requisito_id, COUNT(*) AS n FROM cola_evidencias '
      'WHERE reporte_local_id = ? AND org_id = ? AND profile_id = ? '
      "AND subida_estado != 'confirmada' "
      'GROUP BY requisito_id',
      [borradorId, orgId, profileId],
    );
    return <String, int>{
      for (final fila in filas)
        (fila['requisito_id'] ?? '').toString(): (fila['n'] as int?) ?? 0,
    };
  }

  /// Pasa las fotos de un borrador al reporte que acaba de encolarse.
  ///
  /// POR QUE HAY UN BORRADOR Y NO SE USA EL ID DEL REPORTE DIRECTO
  /// ------------------------------------------------------------
  /// La foto se saca ANTES de guardar: cuando el técnico aprieta el obturador,
  /// la fila de `cola_seguimiento` todavía no existe. Encolarla recién al
  /// guardar sería tenerla sólo en memoria mientras tanto, y una app que muere
  /// con la pantalla abierta se llevaría una foto que ya se tomó en la calle.
  ///
  /// Así que nace con el id del borrador y se repunta acá, en una sola
  /// escritura. El id del reporte sigue siendo el que arma `encolarSeguimiento`
  /// —legible en un volcado y clave de idempotencia—, sin tocarlo.
  Future<void> reasignarEvidenciasDeBorrador({
    required String borradorId,
    required String reporteLocalId,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final n = await db.update(
      'cola_evidencias',
      <String, Object?>{'reporte_local_id': reporteLocalId},
      where: 'reporte_local_id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [borradorId, orgId, profileId],
    );
    if (n > 0) {
      _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_evidencias');
    }
  }

  /// Tira las fotos de un borrador que nunca se guardó.
  ///
  /// Sin esto quedarían para siempre: `getEvidenciasPendientes` las excluye --no
  /// tienen evento-- así que no subirían nunca ni nadie las vería. Un archivo
  /// que no se puede ver y no se puede subir es basura que ocupa el teléfono de
  /// alguien que trabaja en la calle.
  ///
  /// Borra la fila y el archivo. Si el archivo ya no está, no es un error.
  Future<int> descartarEvidenciasDeBorrador({
    required String borradorId,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final filas = await db.query(
      'cola_evidencias',
      columns: ['archivo_path'],
      where: 'reporte_local_id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [borradorId, orgId, profileId],
    );
    for (final fila in filas) {
      final Object? ruta = fila['archivo_path'];
      if (ruta is String && ruta.isNotEmpty) {
        try {
          final f = File(ruta);
          if (await f.exists()) {
            await f.delete();
          }
        } catch (_) {
          // Que no se pueda borrar el archivo no justifica dejar la fila: lo
          // que importa es que no quede una subida fantasma.
        }
      }
    }
    final n = await db.delete(
      'cola_evidencias',
      where: 'reporte_local_id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [borradorId, orgId, profileId],
    );
    if (n > 0) {
      _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_evidencias');
    }
    return n;
  }

  /// Sella las fotos de un reporte con el id que devolvió el servidor.
  ///
  /// Hasta que esto corre, esas fotos no son visibles para la sincronización:
  /// `getEvidenciasPendientes` las deja fuera a propósito. Devuelve cuántas
  /// quedaron listas, que es lo que le dice a quien llama si vale la pena
  /// volver a correr la cola.
  Future<int> sellarEvidenciasDelReporte({
    required String reporteLocalId,
    required String eventoId,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final n = await db.update(
      'cola_evidencias',
      <String, Object?>{'evento_id': eventoId},
      where:
          'reporte_local_id = ? AND org_id = ? AND profile_id = ? '
          'AND evento_id IS NULL',
      whereArgs: [reporteLocalId, orgId, profileId],
    );
    if (n > 0) {
      _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_evidencias');
    }
    return n;
  }

  /// Cuántas fotos de ESTE reporte siguen esperando a su evento.
  ///
  /// Sirve para decírselo al técnico: una foto sacada y no subida es un hecho
  /// que tiene que poder ver.
  Future<int> contarEvidenciasDelReporte({
    required String reporteLocalId,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final filas = await db.rawQuery(
      'SELECT COUNT(*) AS n FROM cola_evidencias '
      'WHERE reporte_local_id = ? AND org_id = ? AND profile_id = ? '
      "AND subida_estado != 'confirmada'",
      [reporteLocalId, orgId, profileId],
    );
    final Object? n = filas.isEmpty ? null : filas.first['n'];
    return n is int ? n : 0;
  }

  /// La identidad es obligatoria aunque el `id` ya sea único.
  ///
  /// El id de una mutación es un UUID y basta para encontrar la fila, así que
  /// pedir org y perfil parece de más. Lo que compra es que una escritura no
  /// PUEDA tocar la fila de otra cuenta ni por error de programación: si el
  /// filtro no coincide, la actualización no escribe nada en vez de escribir
  /// donde no debía. Cerrado por defecto, no abierto por descuido.
  Future<void> updateMutacionEstado({
    required String id,
    required String orgId,
    required String profileId,
    required String estado,
    String? errorMensaje,
  }) async {
    final db = await database;
    await db.update(
      'cola_mutaciones',
      {'estado': estado, 'error_mensaje': errorMensaje},
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [id, orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_mutaciones');
  }

  /// Misma regla que `updateMutacionEstado`: la identidad va en el WHERE.
  Future<void> updateEvidenciaEstado({
    required String id,
    required String orgId,
    required String profileId,
    required String subidaEstado,
    String? signedUploadUrl,
    String? uploadMethod,
    String? uploadHeadersJson,
    bool? uploadRequiereAuth,
    String? backendEvidenciaId,
    String? errorMensaje,
    String? registroIdempotencyKey,
    String? confirmacionIdempotencyKey,
  }) async {
    final db = await database;
    final Map<String, dynamic> data = {'subida_estado': subidaEstado};
    if (signedUploadUrl != null) data['signed_upload_url'] = signedUploadUrl;
    if (uploadMethod != null) data['upload_method'] = uploadMethod;
    if (uploadHeadersJson != null) {
      data['upload_headers_json'] = uploadHeadersJson;
    }
    if (uploadRequiereAuth != null) {
      data['upload_requiere_auth'] = uploadRequiereAuth ? 1 : 0;
    }
    if (backendEvidenciaId != null) {
      data['backend_evidencia_id'] = backendEvidenciaId;
    }
    if (errorMensaje != null) data['error_mensaje'] = errorMensaje;
    if (registroIdempotencyKey != null) {
      data['registro_idempotency_key'] = registroIdempotencyKey;
    }
    if (confirmacionIdempotencyKey != null) {
      data['confirmacion_idempotency_key'] = confirmacionIdempotencyKey;
    }

    await db.update(
      'cola_evidencias',
      data,
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [id, orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_evidencias');
  }

  Future<void> updateOrdenRevisionYEstado({
    required String orgId,
    required String profileId,
    required String ordenId,
    required int nuevaRevision,
    required String nuevoEstado,
  }) async {
    final db = await database;
    await db.update(
      'local_ordenes',
      {
        'revision': nuevaRevision,
        'estado': nuevoEstado,
        'updated_at': DateTime.now().millisecondsSinceEpoch,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [ordenId, orgId, profileId],
    );
  }

  // ---------------------------------------------------------------------------
  // Materiales: el kit que se lleva y lo que se gasta
  //
  // El espejo del kit y la cola de movimientos viven separados a proposito. El
  // kit es lo que dijo el servidor la ultima vez que hubo senal; la cola es lo
  // que paso despues. Mezclarlos --guardar un saldo ya descontado-- haria que
  // un reintento descontara dos veces, porque la cola volveria a aplicarse
  // sobre un numero que ya la incluia.
  //
  // Por eso `saldoLocalDe` suma las dos cosas en el momento de leer, y nunca
  // escribe el resultado.
  // ---------------------------------------------------------------------------

  /// Reemplaza el espejo del kit con lo que acaba de decir el servidor.
  ///
  /// Se borra y se reescribe en una transaccion en vez de ir fila por fila: un
  /// material que dejo de estar en el kit tiene que desaparecer, y un upsert
  /// sin borrado lo dejaria para siempre mostrando un saldo que ya no existe.
  /// Encola un reporte de seguimiento escrito por el tecnico.
  ///
  /// Devuelve el `id`, que ES la clave de idempotencia. Quien lo llama no la
  /// genera dos veces: si el envio falla, se reintenta con la MISMA, porque una
  /// clave nueva por intento es un identificador unico y no una clave
  /// idempotente -- y el servidor contaria dos reportes donde hubo uno.
  Future<String> encolarSeguimiento({
    required String ordenId,
    required String orgId,
    required String profileId,
    required String momento,
    required Map<String, dynamic> respuestas,
    bool requiereNoc = false,
    bool detener = true,
    DateTime? capturadoEn,
    String? idFijo,
  }) async {
    final db = await database;
    final DateTime cuando = capturadoEn ?? DateTime.now();
    // El id lleva la orden y el momento para que sea legible en un volcado, y un
    // sufijo de reloj para que dos reportes del mismo momento no choquen.
    //
    // `idFijo` es para el reporte que NO puede repetirse: el de cierre que sale
    // del botón «Finalizar» (17/10/2026). Un reintento de finalizar trae el
    // mismo id, la fila ya está y no se escribe otra; y como el id viaja como
    // `Idempotency-Key`, el servidor tampoco registra dos.
    final String id =
        idFijo ?? 'seg-$ordenId-$momento-${cuando.millisecondsSinceEpoch}';
    if (idFijo != null) {
      final List<Map<String, Object?>> ya = await db.query(
        'cola_seguimiento',
        columns: <String>['id'],
        where: 'id = ?',
        whereArgs: <Object?>[idFijo],
        limit: 1,
      );
      if (ya.isNotEmpty) return idFijo;
    }

    await db.insert('cola_seguimiento', <String, Object?>{
      'id': id,
      'org_id': orgId,
      'profile_id': profileId,
      'orden_id': ordenId,
      'momento': momento,
      'respuestas_json': jsonEncode(respuestas),
      'requiere_noc': requiereNoc ? 1 : 0,
      'detener': detener ? 1 : 0,
      // La hora de ESCRITURA, no la de subida. Ver la tabla.
      'capturado_en_dispositivo': cuando.toUtc().toIso8601String(),
      'estado': 'pendiente',
      'created_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);

    return id;
  }

  /// Si ya hay un reporte con ese id en el teléfono, subido o no.
  Future<bool> existeSeguimiento(String id) async {
    final db = await database;
    final List<Map<String, Object?>> filas = await db.query(
      'cola_seguimiento',
      columns: <String>['id'],
      where: 'id = ?',
      whereArgs: <Object?>[id],
      limit: 1,
    );
    return filas.isNotEmpty;
  }

  /// Los reportes que todavia tienen que subir, en el orden en que se escribieron.
  ///
  /// El orden importa: un AVANCE y despues un CIERRE no se pueden subir al revés,
  /// porque el servidor se niega a cerrar lo que no empezo. `next_attempt_at`
  /// respeta la espera de un reintento.
  Future<List<Map<String, dynamic>>> seguimientosPendientes({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final int ahora = DateTime.now().millisecondsSinceEpoch;
    return db.query(
      'cola_seguimiento',
      where: "org_id = ? AND profile_id = ? AND estado = 'pendiente' AND next_attempt_at <= ?",
      whereArgs: [orgId, profileId, ahora],
      orderBy: 'created_at ASC',
    );
  }

  /// Cuantos reportes de seguimiento esperan subir. Para el sello de
  /// sincronizacion, que es lo unico que le dice al tecnico que algo no salio.
  /// Reportes de seguimiento que todavía no salieron del teléfono.
  ///
  /// [ordenId] ACOTA LA CUENTA A UNA ORDEN, y no es un lujo: sin él esta
  /// función devolvía la cola **completa** del técnico mientras la pantalla
  /// la rotulaba «reportes escritos acá». Un reporte pendiente de la orden
  /// anterior aparecía como pendiente de la orden que se está mirando, donde
  /// nadie escribió nada. Medido el 06/10/2026 leyendo los dos llamadores.
  ///
  /// Sin [ordenId] sigue devolviendo la cola entera, que es lo correcto para
  /// la franja general — pero entonces el texto tiene que decir que es
  /// general.
  Future<int> contarSeguimientosPendientes({
    required String orgId,
    required String profileId,
    String? ordenId,
  }) async {
    final db = await database;
    final filas = await db.rawQuery(
      "SELECT COUNT(*) AS n FROM cola_seguimiento "
      "WHERE org_id = ? AND profile_id = ? AND estado = 'pendiente'"
      "${ordenId == null ? '' : ' AND orden_id = ?'}",
      <Object?>[orgId, profileId, ?ordenId],
    );
    final Object? n = filas.isEmpty ? 0 : filas.first['n'];
    return n is int ? n : 0;
  }

  /// Marca como subido.
  Future<void> marcarSeguimientoSubido(String id) async {
    final db = await database;
    await db.update(
      'cola_seguimiento',
      <String, Object?>{
        'estado': 'sincronizado',
        'confirmado_en': DateTime.now().millisecondsSinceEpoch,
        'error_mensaje': null,
        'errores_json': null,
      },
      where: 'id = ?',
      whereArgs: [id],
    );
  }

  /// Anota que un intento fallo.
  ///
  /// `estadoFinal` distingue las dos cosas que no son lo mismo:
  ///
  ///   `pendiente`  se reintenta, con una espera que crece
  ///   cualquier otro  NO se reintenta -- el servidor dijo algo que no va a
  ///                   cambiar solo, como un formulario incompleto
  ///
  /// Reintentar un rechazo de validacion para siempre es un bucle que gasta
  /// bateria y nunca va a entrar.
  Future<void> marcarSeguimientoConError({
    required String id,
    required String estadoFinal,
    String? mensaje,
    Map<String, dynamic>? erroresPorCampo,
    int? esperarSegundos,
  }) async {
    final db = await database;
    final filas = await db.query(
      'cola_seguimiento',
      columns: <String>['intentos'],
      where: 'id = ?',
      whereArgs: [id],
      limit: 1,
    );
    final Object? previos = filas.isEmpty ? 0 : filas.first['intentos'];
    final int intentos = (previos is int ? previos : 0) + 1;

    // La espera crece con los intentos y tiene techo: sin tope, un reporte que
    // falla diez veces no se vuelve a intentar hasta el dia siguiente.
    final int espera =
        esperarSegundos ?? <int>[30, 120, 300, 900][intentos.clamp(1, 4) - 1];

    await db.update(
      'cola_seguimiento',
      <String, Object?>{
        'estado': estadoFinal,
        'intentos': intentos,
        'error_mensaje': mensaje,
        'errores_json': erroresPorCampo == null
            ? null
            : jsonEncode(erroresPorCampo),
        'next_attempt_at': estadoFinal == 'pendiente'
            ? DateTime.now()
                  .add(Duration(seconds: espera))
                  .millisecondsSinceEpoch
            : 0,
      },
      where: 'id = ?',
      whereArgs: [id],
    );
  }

  /// Encola un pedido de material. Sube cuando haya señal.
  ///
  /// La clave de idempotencia es el `id` de la fila, generado ACÁ: así un
  /// reenvío es el mismo pedido y no uno nuevo. Generarla al enviar sería un
  /// identificador único por intento, que no es una clave idempotente.
  Future<void> encolarPedidoDeMaterial({
    required String orgId,
    required String profileId,
    required String id,
    required String materialId,
    required String materialNombre,
    required String cantidad,
    String motivo = '',
    String? ordenId,
  }) async {
    final db = await database;
    await db.insert('cola_pedidos_material', <String, Object?>{
      'id': id,
      'org_id': orgId,
      'profile_id': profileId,
      'material_id': materialId,
      'material_nombre': materialNombre,
      'cantidad': cantidad,
      'motivo': motivo,
      'orden_id': ordenId,
      'estado': 'pendiente',
      'created_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.ignore);
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_pedidos_material',
    );
  }

  /// Los pedidos de esta persona, lo más nuevo primero.
  Future<List<Map<String, dynamic>>> leerPedidosDeMaterial({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.query(
      'cola_pedidos_material',
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[orgId, profileId],
      orderBy: 'created_at DESC',
      limit: 50,
    );
  }

  /// Los que todavía no subieron **y a los que ya les toca**.
  ///
  /// Se filtra por `org` y `profile` igual que todo lo demás: un teléfono de
  /// cuadrilla pasa de mano en mano, y el pedido del que salió no se manda con
  /// la sesión del que entró.
  Future<List<Map<String, dynamic>>> pedidosPendientes({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.query(
      'cola_pedidos_material',
      where:
          "estado = 'pendiente' AND org_id = ? AND profile_id = ? "
          'AND next_attempt_at <= ?',
      whereArgs: <Object?>[
        orgId,
        profileId,
        DateTime.now().millisecondsSinceEpoch,
      ],
      orderBy: 'created_at ASC',
      limit: 50,
    );
  }

  /// Subió. Queda a la vista como enviado, no se borra: el técnico tiene que
  /// poder ver que pidió, y una fila que desaparece se lee como «no se mandó».
  Future<void> marcarPedidoEnviado({
    required String id,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    await db.update(
      'cola_pedidos_material',
      <String, Object?>{'estado': 'enviado', 'error_mensaje': null},
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_pedidos_material',
    );
  }

  /// No subió.
  ///
  /// `definitivo` separa dos cosas que se ven iguales y no lo son: un 400 por
  /// una cantidad que el servidor no acepta daría el mismo resultado para
  /// siempre, y reintentarlo es ruido; un corte de red se reintenta. Un pedido
  /// definitivo queda `fallido` CON su motivo a la vista — nunca se borra, que
  /// es la única forma de que el técnico sepa que ese material no viene.
  Future<void> registrarFalloPedido({
    required String id,
    required String orgId,
    required String profileId,
    required String errorMensaje,
    required int intentos,
    bool definitivo = false,
    int? nextAttemptAt,
  }) async {
    final db = await database;
    await db.update(
      'cola_pedidos_material',
      <String, Object?>{
        'estado': definitivo ? 'fallido' : 'pendiente',
        'error_mensaje': errorMensaje,
        'intentos': intentos + 1,
        'next_attempt_at': nextAttemptAt ?? 0,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_pedidos_material',
    );
  }

  /// Guarda lo que trajo el servidor, sin pisar lo que ya se leyó acá.
  ///
  /// `conflictAlgorithm: ignore` y después un update de los campos del
  /// servidor: si se usara `replace`, una notificación marcada como leída sin
  /// señal volvería a aparecer sin leer en la próxima sincronización, y el
  /// contador subiría solo. Eso hace que la gente deje de mirarlo.
  Future<void> guardarNotificaciones({
    required String orgId,
    required String profileId,
    required List<Map<String, dynamic>> notificaciones,
  }) async {
    final db = await database;
    final lote = db.batch();
    for (final n in notificaciones) {
      final String id = (n['id'] ?? '').toString();
      if (id.isEmpty) continue;
      lote.insert('local_notificaciones', <String, Object?>{
        'id': id,
        'org_id': orgId,
        'profile_id': profileId,
        'verbo': (n['verb'] ?? '').toString(),
        'titulo': (n['entity_name'] ?? '').toString(),
        'enlace': n['link']?.toString(),
        'datos_json': n['data'] == null ? null : jsonEncode(n['data']),
        'creada_en': (n['created_at'] ?? '').toString(),
        'leida_en': n['read_at']?.toString(),
        'leida_subida': n['read_at'] == null ? 0 : 1,
      }, conflictAlgorithm: ConflictAlgorithm.ignore);

      // Lo que SI se actualiza de una fila que ya estaba: el contenido puede
      // cambiar; la marca de leído local NO se toca.
      lote.update(
        'local_notificaciones',
        <String, Object?>{
          'titulo': (n['entity_name'] ?? '').toString(),
          'datos_json': n['data'] == null ? null : jsonEncode(n['data']),
        },
        where: 'id = ?',
        whereArgs: [id],
      );
    }
    await lote.commit(noResult: true);
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'local_notificaciones',
    );
  }

  /// Las notificaciones de esta persona, lo más nuevo primero.
  Future<List<Map<String, dynamic>>> leerNotificaciones({
    required String orgId,
    required String profileId,
    int limite = 50,
  }) async {
    final db = await database;
    return await db.query(
      'local_notificaciones',
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: [orgId, profileId],
      orderBy: 'creada_en DESC',
      limit: limite,
    );
  }

  /// Cuántas sin leer. Es el número del contador.
  Future<int> contarNotificacionesSinLeer({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final filas = await db.rawQuery(
      'SELECT COUNT(*) AS n FROM local_notificaciones '
      'WHERE org_id = ? AND profile_id = ? AND leida_en IS NULL',
      [orgId, profileId],
    );
    final Object? n = filas.isEmpty ? null : filas.first['n'];
    return n is int ? n : 0;
  }

  /// Marca una como leída ACÁ. Subirla es otro paso.
  ///
  /// Se separa a propósito: marcar leído sin señal tiene que quedar marcado en
  /// el acto —el técnico ya la leyó— y el servidor se entera cuando se pueda.
  Future<void> marcarNotificacionLeida({
    required String id,
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    await db.update(
      'local_notificaciones',
      <String, Object?>{
        'leida_en': DateTime.now().toUtc().toIso8601String(),
        'leida_subida': 0,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ? AND leida_en IS NULL',
      whereArgs: [id, orgId, profileId],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'local_notificaciones',
    );
  }

  /// Las marcas de leído que todavía no subieron.
  Future<List<String>> lecturasSinSubir({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final filas = await db.query(
      'local_notificaciones',
      columns: ['id'],
      where:
          'org_id = ? AND profile_id = ? AND leida_en IS NOT NULL '
          'AND leida_subida = 0',
      whereArgs: [orgId, profileId],
    );
    return filas.map((f) => f['id'] as String).toList();
  }

  Future<void> marcarLecturaSubida(String id) async {
    final db = await database;
    await db.update(
      'local_notificaciones',
      <String, Object?>{'leida_subida': 1},
      where: 'id = ?',
      whereArgs: [id],
    );
  }

  /// Guarda el material de una orden tal como lo mando el servidor.
  Future<void> guardarMaterialesDeOrden({
    required String ordenId,
    required String orgId,
    required Map<String, dynamic> materiales,
  }) async {
    final db = await database;
    await db.insert('local_materiales_orden', <String, Object?>{
      'orden_id': ordenId,
      'org_id': orgId,
      'materiales_json': jsonEncode(materiales),
      'sincronizado_en': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  /// Guarda las visitas anteriores que trajo el servidor.
  Future<void> guardarHistorialDeServicio({
    required String ordenId,
    required String orgId,
    required Map<String, dynamic> historial,
  }) async {
    final db = await database;
    await db.insert('local_historial_servicio', <String, Object?>{
      'orden_id': ordenId,
      'org_id': orgId,
      'historial_json': jsonEncode(historial),
      'sincronizado_en': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  /// El historial de una orden, o `null` si nunca se trajo.
  ///
  /// La misma regla que el material y el seguimiento: `null` es «no se sabe» y
  /// no «no hubo visitas». Dibujar una lista vacía ahí le diría al técnico que
  /// es la primera vez que vienen, que es justo la respuesta equivocada frente a
  /// un cliente que dice que ya llamó tres veces.
  Future<Map<String, dynamic>?> leerHistorialDeServicio({
    required String ordenId,
    required String orgId,
  }) async {
    final db = await database;
    final filas = await db.query(
      'local_historial_servicio',
      where: 'orden_id = ? AND org_id = ?',
      whereArgs: [ordenId, orgId],
      limit: 1,
    );
    if (filas.isEmpty) return null;
    final Object? crudo = filas.first['historial_json'];
    if (crudo is! String || crudo.isEmpty) return null;
    try {
      final Object? d = jsonDecode(crudo);
      if (d is! Map) return null;
      return Map<String, dynamic>.from(d);
    } catch (_) {
      return null;
    }
  }

  /// El material de una orden, o `null` si nunca se trajo.
  ///
  /// La misma regla que el seguimiento: `null` es "no se sabe" y no "no hubo
  /// material". Una pantalla vacia diria que en este trabajo no se uso nada.
  Future<Map<String, dynamic>?> leerMaterialesDeOrden({
    required String ordenId,
    required String orgId,
  }) async {
    final db = await database;
    final filas = await db.query(
      'local_materiales_orden',
      where: 'orden_id = ? AND org_id = ?',
      whereArgs: [ordenId, orgId],
      limit: 1,
    );
    if (filas.isEmpty) {
      return null;
    }
    final Object? crudo = filas.first['materiales_json'];
    if (crudo is! String || crudo.isEmpty) {
      return null;
    }
    try {
      final Object? d = jsonDecode(crudo);
      if (d is! Map) {
        return null;
      }
      return <String, dynamic>{
        ...Map<String, dynamic>.from(d),
        'sincronizado_en': filas.first['sincronizado_en'],
      };
    } catch (_) {
      return null;
    }
  }

  /// Guarda el seguimiento de una orden tal como lo mando el servidor.
  ///
  /// Se guarda el JSON entero, sin interpretarlo: el telefono dibuja lo que le
  /// llega. Ver `_crearTablaDeSeguimiento` sobre por que no hay una fila por
  /// evento.
  Future<void> guardarSeguimiento({
    required String ordenId,
    required String orgId,
    required Map<String, dynamic> seguimiento,
  }) async {
    final db = await database;
    await db.insert('local_seguimiento', <String, Object?>{
      'orden_id': ordenId,
      'org_id': orgId,
      'seguimiento_json': jsonEncode(seguimiento),
      'sincronizado_en': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  /// El ultimo seguimiento conocido de una orden, o `null` si nunca se trajo.
  ///
  /// LA DIFERENCIA ENTRE `null` Y UNA LISTA VACIA ES TODO EL SENTIDO DE ESTO.
  ///
  /// `null` significa "nunca se descargo en este telefono" -- y la pantalla tiene
  /// que decir eso, no mostrar una linea de tiempo vacia que se lee como "este
  /// trabajo no tiene historia". Es la misma regla que el inventario ya aplica:
  /// desconocido no es cero.
  ///
  /// Devuelve tambien `sincronizado_en`, porque un espejo sin su hora invita a
  /// leerlo como si fuera de ahora.
  Future<Map<String, dynamic>?> leerSeguimiento({
    required String ordenId,
    required String orgId,
  }) async {
    final db = await database;
    final filas = await db.query(
      'local_seguimiento',
      where: 'orden_id = ? AND org_id = ?',
      whereArgs: [ordenId, orgId],
      limit: 1,
    );
    if (filas.isEmpty) {
      return null;
    }

    final fila = filas.first;
    final crudo = fila['seguimiento_json'];
    if (crudo is! String || crudo.isEmpty) {
      return null;
    }

    try {
      final decodificado = jsonDecode(crudo);
      if (decodificado is! Map) {
        return null;
      }
      return <String, dynamic>{
        ...Map<String, dynamic>.from(decodificado),
        'sincronizado_en': fila['sincronizado_en'],
      };
    } catch (_) {
      // Un JSON corrupto se trata como "no hay": mejor decir que no se sabe que
      // dibujar media historia.
      return null;
    }
  }

  Future<void> reemplazarKit({
    required String orgId,
    required String profileId,
    required List<Map<String, dynamic>> materiales,
  }) async {
    final db = await database;
    final ahora = DateTime.now().millisecondsSinceEpoch;

    await db.transaction((txn) async {
      await txn.delete(
        'local_kit',
        where: 'org_id = ? AND profile_id = ?',
        whereArgs: [orgId, profileId],
      );
      for (final material in materiales) {
        await txn.insert('local_kit', <String, Object?>{
          'org_id': orgId,
          'profile_id': profileId,
          'codigo': material['codigo']?.toString() ?? '',
          'nombre': material['nombre']?.toString() ?? '',
          'categoria': material['categoria']?.toString() ?? '',
          'clase': material['clase']?.toString() ?? 'consumible',
          'unidad': material['unidad']?.toString() ?? 'unidades',
          // Las cantidades se guardan como TEXTO, igual que viajan. 42.5
          // metros en coma flotante dejan de ser 42.5 en cuanto alguien suma,
          // y un saldo que falla por milesimas no se distingue de un
          // descuadre real.
          'recibido': material['recibido']?.toString() ?? '0',
          'consumido': material['consumido']?.toString() ?? '0',
          'devuelto': material['devuelto']?.toString() ?? '0',
          'disponible': material['disponible']?.toString() ?? '0',
          'series_json': jsonEncode(material['series'] ?? <String>[]),
          'series_instaladas_json':
              jsonEncode(material['series_instaladas'] ?? <dynamic>[]),
          'acta': material['acta']?.toString() ?? '',
          'entregado_en': material['entregado_en']?.toString(),
          // La regla de cantidad viaja con el material para poder avisar sin
          // senal. Si llegara solo al sincronizar, el aviso apareceria horas
          // despues de que el material ya se gasto.
          'regla_json': material['regla'] == null
              ? null
              : jsonEncode(material['regla']),
          'updated_at': ahora,
        }, conflictAlgorithm: ConflictAlgorithm.replace);
      }
    });
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'local_kit');
  }

  Future<List<Map<String, dynamic>>> getKit({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return db.query(
      'local_kit',
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: [orgId, profileId],
      orderBy: 'categoria ASC, nombre ASC',
    );
  }

  /// Encola un movimiento que acaba de ocurrir.
  ///
  /// `id` es la clave de idempotencia y la pone quien llama, una sola vez: el
  /// servidor la usa para reconocer un reintento. Regenerarla al reintentar es
  /// exactamente lo que duplica un consumo, asi que no se genera aca.
  Future<void> encolarMovimientoMaterial({
    required String id,
    required String orgId,
    required String profileId,
    required String materialCodigo,
    required String tipo,
    required String cantidad,
    String materialNombre = '',
    String serie = '',
    String? ordenId,
    int? ordenNumero,
    String motivoTecnico = '',
    DateTime? ocurridoEn,
  }) async {
    final db = await database;
    await db.insert(
      'cola_movimientos_material',
      <String, Object?>{
        'id': id,
        'org_id': orgId,
        'profile_id': profileId,
        'material_codigo': materialCodigo,
        'material_nombre': materialNombre,
        'tipo': tipo,
        'cantidad': cantidad,
        'serie': serie,
        'orden_id': ordenId,
        'orden_numero': ordenNumero,
        'motivo_tecnico': motivoTecnico,
        'estado': 'pendiente',
        'intentos': 0,
        'next_attempt_at': 0,
        'ocurrido_en': (ocurridoEn ?? DateTime.now()).toIso8601String(),
        'created_at': DateTime.now().millisecondsSinceEpoch,
      },
      // Encolar dos veces el mismo id es un reintento de la pantalla, no un
      // consumo nuevo: se ignora en vez de romper.
      conflictAlgorithm: ConflictAlgorithm.ignore,
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_movimientos_material',
    );
  }

  /// Los movimientos que toca intentar ahora.
  ///
  /// `soloListosHasta` deja afuera los que estan esperando su turno despues de
  /// un fallo: sin eso, un error permanente se reintentaria en cada ciclo y
  /// gastaria la bateria de alguien que esta trabajando.
  Future<List<Map<String, dynamic>>> getMovimientosMaterialPendientes({
    required String orgId,
    required String profileId,
    int? soloListosHasta,
  }) async {
    final db = await database;
    final ahora = soloListosHasta ?? DateTime.now().millisecondsSinceEpoch;
    return db.query(
      'cola_movimientos_material',
      where:
          'org_id = ? AND profile_id = ? AND estado IN (?, ?) '
          'AND next_attempt_at <= ?',
      whereArgs: [orgId, profileId, 'pendiente', 'error', ahora],
      orderBy: 'created_at ASC',
    );
  }

  /// Todo lo que esta persona tiene sin confirmar, sin importar su turno.
  ///
  /// Es lo que mira el cierre de sesion: ahi la pregunta no es "que se puede
  /// reintentar ahora" sino "que se perderia si borro".
  Future<List<Map<String, dynamic>>> getMovimientosMaterialSinConfirmar({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return db.query(
      'cola_movimientos_material',
      where: 'org_id = ? AND profile_id = ? AND estado != ?',
      whereArgs: [orgId, profileId, 'confirmado'],
      orderBy: 'created_at ASC',
    );
  }

  /// Lo que se registro como usado en una orden concreta.
  ///
  /// Incluye lo confirmado y lo que todavia espera: para quien esta en la
  /// casa del cliente, un conector que ya puso es un conector que ya puso,
  /// haya subido o no.
  Future<List<Map<String, dynamic>>> getMovimientosMaterialDeOrden({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    return db.query(
      'cola_movimientos_material',
      where: 'org_id = ? AND profile_id = ? AND orden_id = ?',
      whereArgs: [orgId, profileId, ordenId],
      orderBy: 'created_at ASC',
    );
  }

  /// Los que el servidor acepto pero con novedad: descuadre o conflicto.
  ///
  /// Estan confirmados --ya subieron-- y aun asi hay que mostrarlos: un
  /// conflicto que se resuelve solo, en silencio, es un equipo que figura
  /// instalado dos veces y nadie se entera.
  Future<List<Map<String, dynamic>>> getMovimientosMaterialConNovedad({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return db.query(
      'cola_movimientos_material',
      where:
          'org_id = ? AND profile_id = ? AND resultado IS NOT NULL '
          'AND resultado != ?',
      whereArgs: [orgId, profileId, 'aceptado'],
      orderBy: 'created_at DESC',
    );
  }

  /// Marca un grupo como "enviando", antes de salir a la red.
  ///
  /// Sirve para que la pantalla pueda distinguir lo que esta en vuelo de lo
  /// que todavia no salio, y para que un segundo ciclo de sincronizacion no
  /// vuelva a tomar lo que ya va en camino.
  Future<void> marcarMovimientosEnviando({
    required String orgId,
    required String profileId,
    required List<String> ids,
  }) async {
    if (ids.isEmpty) return;
    final db = await database;
    final marcas = List.filled(ids.length, '?').join(',');
    await db.rawUpdate(
      'UPDATE cola_movimientos_material SET estado = ? '
      'WHERE org_id = ? AND profile_id = ? AND id IN ($marcas)',
      <Object?>['enviando', orgId, profileId, ...ids],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_movimientos_material',
    );
  }

  /// El servidor contesto por este movimiento.
  ///
  /// `resultado` es lo que dijo --aceptado, descuadre, conflicto-- y es
  /// distinto del estado de sincronizacion: los tres CONFIRMAN que el
  /// movimiento subio. Mezclarlos haria que un descuadre pareciera un fallo de
  /// red y se reintentara para siempre.
  /// El servidor aceptó —o rechazó— un movimiento.
  ///
  /// CUANDO SE ACEPTA, EL CONSUMO PASA AL KIT
  /// ----------------------------------------
  /// El saldo que ve el técnico es lo que dijo el servidor en `local_kit` más
  /// lo que todavía está en la cola sin confirmar. Al confirmar, el movimiento
  /// sale de esa cuenta — y si `local_kit` no se actualizara, el saldo
  /// **rebotaría**: dos conectores consumidos harían bajar el disponible de
  /// diez a ocho, y al volver la señal subiría solo a diez otra vez, hasta que
  /// el servidor mandara el kit recalculado.
  ///
  /// Eso es peor que un número desactualizado: es un número que se mueve sin
  /// que nadie lo haya tocado, justo en la pantalla donde alguien decide si le
  /// alcanza el material para el próximo trabajo. Y si la bajada del kit falla
  /// —sincronizar son dos peticiones, no una—, la mentira se queda.
  ///
  /// Por eso el consumo aceptado se suma acá. Cuando después baje el kit del
  /// servidor, `reemplazarKit` pisa la fila entera, así que no hay doble
  /// conteo.
  ///
  /// Lo encontró la prueba del día completo: cada pieza estaba bien y el
  /// conjunto mentía.
  Future<void> confirmarMovimientoMaterial({
    required String id,
    required String orgId,
    required String profileId,
    required String resultado,
    String motivo = '',
  }) async {
    final db = await database;

    // Qué movimiento es, antes de marcarlo: después ya no está pendiente.
    final List<Map<String, dynamic>> filas = await db.query(
      'cola_movimientos_material',
      columns: <String>['material_codigo', 'tipo', 'cantidad', 'estado'],
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[id, orgId, profileId],
      limit: 1,
    );

    await db.update(
      'cola_movimientos_material',
      <String, Object?>{
        'estado': 'confirmado',
        'resultado': resultado,
        'motivo': motivo,
        'error_mensaje': null,
        'confirmado_en': DateTime.now().millisecondsSinceEpoch,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [id, orgId, profileId],
    );

    // Sólo lo aceptado entra al kit. Un descuadre o un conflicto no: el
    // servidor no los contabilizó, y sumarlos acá haría que el teléfono y la
    // oficina discutan por un material que nadie sabe dónde está.
    if (resultado == 'aceptado' && filas.isNotEmpty) {
      final Map<String, dynamic> m = filas.first;
      // Si ya estaba confirmado, no se suma de nuevo: confirmar dos veces el
      // mismo movimiento es algo que un reintento puede hacer.
      if ((m['estado'] ?? '').toString() != 'confirmado') {
        await _sumarAlKit(
          db,
          orgId: orgId,
          profileId: profileId,
          codigo: (m['material_codigo'] ?? '').toString(),
          tipo: (m['tipo'] ?? '').toString(),
          cantidad: (m['cantidad'] ?? '0').toString(),
        );
      }
    }

    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_movimientos_material',
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'local_kit');
  }

  /// Traslada un movimiento ya aceptado a las cifras del kit.
  ///
  /// Las cantidades se guardan como texto, igual que viajan: convertir a coma
  /// flotante y volver hace que 42.5 metros deje de ser 42.5 en cuanto alguien
  /// suma, y un saldo que falla por milésimas no se distingue de un faltante.
  Future<void> _sumarAlKit(
    Database db, {
    required String orgId,
    required String profileId,
    required String codigo,
    required String tipo,
    required String cantidad,
  }) async {
    if (codigo.isEmpty) return;

    final List<Map<String, dynamic>> kit = await db.query(
      'local_kit',
      where: 'org_id = ? AND profile_id = ? AND codigo = ?',
      whereArgs: <Object?>[orgId, profileId, codigo],
      limit: 1,
    );
    if (kit.isEmpty) return;

    final double cuanto = double.tryParse(cantidad.trim()) ?? 0;
    if (cuanto == 0) return;

    final Map<String, Object?> cambios = <String, Object?>{};
    // EL SALDO TAMBIÉN BAJA (18/10/2026). Antes se sumaba solo lo consumido o
    // devuelto, y `disponible` quedaba en el valor viejo hasta la próxima
    // descarga del kit: desde que la pantalla muestra el saldo del servidor,
    // eso hacía que el número «rebotara» al subir el movimiento.
    if (tipo == 'consumo' || tipo == 'devolucion') {
      final double disponible =
          double.tryParse((kit.first['disponible'] ?? '0').toString()) ?? 0;
      cambios['disponible'] = _comoTexto(disponible - cuanto);
    }
    if (tipo == 'consumo') {
      final double antes =
          double.tryParse((kit.first['consumido'] ?? '0').toString()) ?? 0;
      cambios['consumido'] = _comoTexto(antes + cuanto);
    } else if (tipo == 'devolucion') {
      final double antes =
          double.tryParse((kit.first['devuelto'] ?? '0').toString()) ?? 0;
      cambios['devuelto'] = _comoTexto(antes + cuanto);
    } else {
      // Un ajuste lo decide el servidor con el kit completo: no se adivina.
      return;
    }

    await db.update(
      'local_kit',
      cambios,
      where: 'org_id = ? AND profile_id = ? AND codigo = ?',
      whereArgs: <Object?>[orgId, profileId, codigo],
    );
  }

  /// Un número sin cola de decimales cuando no hace falta: 8 y no 8.0.
  static String _comoTexto(double valor) =>
      valor == valor.roundToDouble() ? valor.round().toString() : '$valor';

  /// El envio fallo: se cuenta el intento y se agenda el proximo.
  ///
  /// El mensaje llega ya saneado por quien llama: en esta columna no puede
  /// terminar una URL firmada ni una cabecera de autorizacion, porque la base
  /// del telefono sobrevive al cierre de sesion mientras haya pendientes.
  Future<void> registrarFalloMovimientoMaterial({
    required String id,
    required String orgId,
    required String profileId,
    required int nextAttemptAt,
    String? errorMensaje,
  }) async {
    final db = await database;
    await db.rawUpdate(
      'UPDATE cola_movimientos_material '
      'SET intentos = intentos + 1, next_attempt_at = ?, error_mensaje = ?, '
      "estado = 'error' "
      'WHERE id = ? AND org_id = ? AND profile_id = ?',
      <Object?>[nextAttemptAt, errorMensaje, id, orgId, profileId],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_movimientos_material',
    );
  }

  /// El saldo que se puede mostrar sin señal.
  ///
  /// Es el espejo del servidor ajustado con lo que la cola todavia no subio.
  /// Se calcula al leer y no se guarda: un saldo persistido y una cola que se
  /// reintenta se desincronizan en cuanto algo se reenvia, y despues nadie
  /// sabe cual de los dos numeros es el bueno.
  Future<double> saldoLocalDe({
    required String orgId,
    required String profileId,
    required String codigo,
  }) async {
    final db = await database;
    final filas = await db.query(
      'local_kit',
      columns: ['disponible'],
      where: 'org_id = ? AND profile_id = ? AND codigo = ?',
      whereArgs: [orgId, profileId, codigo],
      limit: 1,
    );
    var saldo = filas.isEmpty
        ? 0.0
        : double.tryParse(filas.first['disponible']?.toString() ?? '0') ?? 0.0;

    // Solo lo que el servidor todavia no confirmo: lo confirmado ya esta
    // descontado dentro de `disponible`.
    final pendientes = await db.query(
      'cola_movimientos_material',
      columns: ['tipo', 'cantidad'],
      where:
          'org_id = ? AND profile_id = ? AND material_codigo = ? '
          'AND estado != ?',
      whereArgs: [orgId, profileId, codigo, 'confirmado'],
    );
    for (final fila in pendientes) {
      final cantidad =
          double.tryParse(fila['cantidad']?.toString() ?? '0') ?? 0.0;
      final tipo = fila['tipo']?.toString() ?? '';
      if (tipo == 'consumo' || tipo == 'devolucion') {
        saldo -= cantidad;
      } else if (tipo == 'ajuste') {
        saldo += cantidad;
      }
    }
    return saldo;
  }

  // ---------------------------------------------------------------------------
  // La jornada: lo que dijo el servidor, guardado para verlo sin senal
  // ---------------------------------------------------------------------------

  /// Reemplaza el espejo de la jornada con lo que acaba de contestar el
  /// servidor. Es un reemplazo y no una fusion: un dato viejo mezclado con uno
  /// nuevo daria un resumen que nunca existio.
  Future<void> guardarJornada({
    required String orgId,
    required String profileId,
    required Map<String, dynamic> datos,
  }) async {
    final db = await database;
    final resumen = datos['resumen'];
    await db.insert('local_jornada', <String, Object?>{
      'org_id': orgId,
      'profile_id': profileId,
      'estado': (datos['estado'] ?? 'pendiente').toString(),
      'resumen_json': jsonEncode(resumen ?? <String, dynamic>{}),
      'detalle_json': jsonEncode(
        (resumen is Map ? resumen['detalle'] : null) ?? <dynamic>[],
      ),
      'series_sin_devolver_json': jsonEncode(
        datos['series_sin_devolver'] ?? <dynamic>[],
      ),
      'transferencias_json': jsonEncode(
        datos['transferencias_pendientes'] ?? <dynamic>[],
      ),
      'motivos_json': jsonEncode(datos['motivos'] ?? <dynamic>[]),
      'puede_cerrar': (datos['puede_cerrar'] == true) ? 1 : 0,
      'actualizado_en': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'local_jornada');
  }

  Future<Map<String, dynamic>?> getJornada({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final filas = await db.query(
      'local_jornada',
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: [orgId, profileId],
      limit: 1,
    );
    return filas.isEmpty ? null : filas.first;
  }

  /// Guarda una diferencia explicada, para que suba cuando haya senal.
  ///
  /// El motivo no puede ir vacio: una diferencia sin explicacion es
  /// exactamente lo que despues nadie puede reconstruir. Se valida aca ademas
  /// de en el servidor porque aca es donde la persona todavia esta parada
  /// frente al material.
  Future<void> encolarIncidencia({
    required String id,
    required String orgId,
    required String profileId,
    required String materialCodigo,
    required String tipo,
    required String cantidad,
    required String motivo,
    String materialNombre = '',
    String serie = '',
    DateTime? ocurridoEn,
  }) async {
    if (motivo.trim().isEmpty) {
      throw ArgumentError('Una diferencia sin motivo no se puede registrar.');
    }
    final db = await database;
    await db.insert('cola_incidencias', <String, Object?>{
      'id': id,
      'org_id': orgId,
      'profile_id': profileId,
      'material_codigo': materialCodigo,
      'material_nombre': materialNombre,
      'tipo': tipo,
      'cantidad': cantidad,
      'serie': serie,
      'motivo': motivo.trim(),
      'estado': 'pendiente',
      'intentos': 0,
      'next_attempt_at': 0,
      'ocurrido_en': (ocurridoEn ?? DateTime.now()).toIso8601String(),
      'created_at': DateTime.now().millisecondsSinceEpoch,
    }, conflictAlgorithm: ConflictAlgorithm.ignore);
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_incidencias',
    );
  }

  Future<List<Map<String, dynamic>>> getIncidenciasPendientes({
    required String orgId,
    required String profileId,
    int? soloListasHasta,
  }) async {
    final db = await database;
    final ahora = soloListasHasta ?? DateTime.now().millisecondsSinceEpoch;
    return db.query(
      'cola_incidencias',
      where:
          'org_id = ? AND profile_id = ? AND estado IN (?, ?) '
          'AND next_attempt_at <= ?',
      whereArgs: [orgId, profileId, 'pendiente', 'error', ahora],
      orderBy: 'created_at ASC',
    );
  }

  Future<List<Map<String, dynamic>>> getIncidenciasSinConfirmar({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return db.query(
      'cola_incidencias',
      where: 'org_id = ? AND profile_id = ? AND estado != ?',
      whereArgs: [orgId, profileId, 'confirmada'],
      orderBy: 'created_at ASC',
    );
  }

  /// Las diferencias explicadas de un material, hayan subido o no.
  ///
  /// La pantalla las necesita para no volver a pedir un motivo que la persona
  /// ya escribio hace cinco minutos y todavia no salio del telefono.
  Future<List<Map<String, dynamic>>> getIncidenciasDeMaterial({
    required String orgId,
    required String profileId,
    required String materialCodigo,
  }) async {
    final db = await database;
    return db.query(
      'cola_incidencias',
      where: 'org_id = ? AND profile_id = ? AND material_codigo = ?',
      whereArgs: [orgId, profileId, materialCodigo],
    );
  }

  Future<void> confirmarIncidencia({
    required String id,
    required String orgId,
    required String profileId,
    required String resultado,
    String? errorMensaje,
  }) async {
    final db = await database;
    await db.update(
      'cola_incidencias',
      <String, Object?>{
        'estado': 'confirmada',
        'resultado': resultado,
        'error_mensaje': errorMensaje,
      },
      where: 'id = ? AND org_id = ? AND profile_id = ?',
      whereArgs: [id, orgId, profileId],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_incidencias',
    );
  }

  Future<void> registrarFalloIncidencia({
    required String id,
    required String orgId,
    required String profileId,
    required int nextAttemptAt,
    String? errorMensaje,
  }) async {
    final db = await database;
    await db.rawUpdate(
      'UPDATE cola_incidencias SET intentos = intentos + 1, '
      "next_attempt_at = ?, error_mensaje = ?, estado = 'error' "
      'WHERE id = ? AND org_id = ? AND profile_id = ?',
      <Object?>[nextAttemptAt, errorMensaje, id, orgId, profileId],
    );
    _notifyChange(
      orgId: orgId,
      profileId: profileId,
      tabla: 'cola_incidencias',
    );
  }

  /// El tecnico afirmo que su jornada termino, aunque no haya senal.
  ///
  /// Se guarda la hora y una clave: la jornada termina en la calle, no cuando
  /// el telefono encuentra red. Lo que NO se hace es marcarla como confirmada
  /// -- eso solo lo dice el servidor, que es quien valida que todo cuadre.
  Future<void> marcarCierreLocal({
    required String orgId,
    required String profileId,
    required String clave,
  }) async {
    final db = await database;
    await db.update(
      'local_jornada',
      <String, Object?>{
        'cierre_local_en': DateTime.now().millisecondsSinceEpoch,
        'cierre_clave': clave,
      },
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: [orgId, profileId],
    );
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'local_jornada');
  }

  // ---------------------------------------------------------------------------
  // Ciclo de vida de los datos locales
  //
  // Lo que sigue existe porque cerrar sesión no borraba nada: las órdenes
  // descargadas -- con el nombre del cliente, su dirección, su teléfono y las
  // coordenadas de su casa -- se quedaban en el teléfono. El filtro por
  // (org_id, profile_id) impide *verlas* con otra cuenta, pero el archivo
  // seguía ahí, y un teléfono de cuadrilla cambia de manos.
  //
  // Borrar sin más tampoco sirve: el trabajo que todavía no subió vive en
  // estas mismas tablas, y borrarlo es destruir la jornada de alguien. Por eso
  // el borrado se pide por identidad y siempre después de contar lo pendiente.
  // ---------------------------------------------------------------------------

  /// Cada (org_id, profile_id) que dejó algo guardado en este dispositivo.
  ///
  /// Se recorren las cuatro tablas y no solo `local_ordenes`: una cuenta puede
  /// no tener órdenes cacheadas y sí una evidencia a medio subir, y esa es
  /// justamente la que no hay que perder de vista.
  Future<List<Map<String, String>>> getIdentidadesLocales() async {
    final db = await database;
    final filas = await db.rawQuery('''
      SELECT DISTINCT org_id, profile_id FROM local_ordenes
      UNION SELECT DISTINCT org_id, profile_id FROM local_datos_dirty
      UNION SELECT DISTINCT org_id, profile_id FROM cola_mutaciones
      UNION SELECT DISTINCT org_id, profile_id FROM cola_evidencias
      UNION SELECT DISTINCT org_id, profile_id FROM local_kit
      UNION SELECT DISTINCT org_id, profile_id FROM cola_movimientos_material
      UNION SELECT DISTINCT org_id, profile_id FROM local_jornada
      UNION SELECT DISTINCT org_id, profile_id FROM cola_incidencias
    ''');
    return filas
        .map(
          (f) => <String, String>{
            'org_id': (f['org_id'] ?? '').toString(),
            'profile_id': (f['profile_id'] ?? '').toString(),
          },
        )
        .where((f) => f['org_id']!.isNotEmpty && f['profile_id']!.isNotEmpty)
        .toList();
  }

  /// Lo pendiente de una identidad, con el detalle que hace falta para
  /// nombrarlo en pantalla: qué orden, qué acción.
  ///
  /// `getSyncCounts` devuelve números; esto devuelve las filas. A alguien que
  /// está por cerrar sesión, "4 cambios" no le dice si puede irse tranquilo:
  /// "OT #4832 · cierre" sí.
  Future<List<Map<String, dynamic>>> getMutacionesPendientesDetalle({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.rawQuery(
      '''
      SELECT m.id, m.tipo, m.orden_id, m.estado, m.error_mensaje, o.numero
      FROM cola_mutaciones m
      LEFT JOIN local_ordenes o
        ON o.id = m.orden_id AND o.org_id = m.org_id AND o.profile_id = m.profile_id
      WHERE m.org_id = ? AND m.profile_id = ?
        AND m.estado IN ('pendiente', 'conflicto', 'error_validacion')
      ORDER BY m.created_at ASC
    ''',
      [orgId, profileId],
    );
  }

  /// Devuelve a la cola los cambios que el servidor RECHAZO, para que se
  /// vuelvan a intentar. Responde cuántos movió.
  ///
  /// POR QUE HACIA FALTA  --  10/11/2026, reportado por el usuario: «los
  /// cambios no se envían desde la app, quedan ahí acumulándose», con la
  /// pastilla en «9 cambios necesitan que alguien lo revise» y la red en
  /// verde.
  ///
  /// Un `conflicto` (409) y un `error_validacion` (400) salen del reintento
  /// automático A PROPOSITO: repetirlos tal cual es un bucle, porque nada va
  /// a cambiar. Pero hasta hoy NADA los devolvía a `pendiente` --el único
  /// método que escribe ese estado, `registrarFalloMutacion`, tiene un solo
  /// llamador y es la rama de 5xx--, así que el aviso mandaba a revisar y no
  /// existía ni el dónde ni el cómo. Quedaban para siempre, contados y sin
  /// salida.
  ///
  /// LA CLAVE DE IDEMPOTENCIA SE RENUEVA, Y ES LO CONTRARIO DE LA REGLA
  /// GENERAL. Normalmente una clave nueva por intento es un identificador
  /// único y no una clave idempotente, y está prohibido. Acá se renueva
  /// porque SIN ESO EL REINTENTO NO EXISTE: medido el 10/11/2026 en
  /// `campo/services/idempotencia.py`, el servidor guarda la respuesta de
  /// todo lo que devuelve menos de 500 --los 400 y los 409 incluidos--, así
  /// que reenviar con la misma clave devuelve el rechazo viejo sin volver a
  /// evaluar nada.
  ///
  /// Y es seguro EXACTAMENTE PARA ESTOS DOS ESTADOS, no en general: un 400 o
  /// un 409 explícito prueba que el servidor evaluó y NO aplicó nada, así que
  /// no hay efecto que se pueda duplicar. Para un timeout, un 5xx o un
  /// `error_auth` no vale --ahí no se sabe si la operación salió-- y por eso
  /// el `where` nombra los dos estados en vez de decir «lo que no está
  /// pendiente».
  ///
  /// La revisión se actualiza a la que el teléfono tiene AHORA de esa orden:
  /// un 409 nace justamente de mandar una revisión vieja, y reintentar con la
  /// misma volvería a chocar. Esto hace que el cambio del técnico PISE el del
  /// servidor, que es lo que el técnico pidió al tocar el botón.
  Future<int> reencolarRechazadas({
    required String orgId,
    required String profileId,
    String? soloId,
  }) async {
    final db = await database;
    final List<Map<String, Object?>> filas = await db.query(
      'cola_mutaciones',
      columns: <String>['id', 'orden_id'],
      where: "org_id = ? AND profile_id = ? "
          "AND estado IN ('conflicto', 'error_validacion')"
          "${soloId != null ? ' AND id = ?' : ''}",
      whereArgs: <Object?>[orgId, profileId, ?soloId],
    );
    if (filas.isEmpty) return 0;

    int movidas = 0;
    for (final Map<String, Object?> fila in filas) {
      final String id = fila['id'] as String;
      final String ordenId = (fila['orden_id'] as String?) ?? '';

      //  La revisión que el teléfono tiene ahora. Si la orden ya no está
      //  local, se deja la que tenía: no se inventa un número.
      int? revisionDeAhora;
      if (ordenId.isNotEmpty) {
        final List<Map<String, Object?>> ord = await db.query(
          'local_ordenes',
          columns: <String>['revision'],
          where: 'id = ? AND org_id = ? AND profile_id = ?',
          whereArgs: <Object?>[ordenId, orgId, profileId],
          limit: 1,
        );
        if (ord.isNotEmpty) revisionDeAhora = ord.first['revision'] as int?;
      }

      await db.update(
        'cola_mutaciones',
        <String, Object?>{
          'estado': 'pendiente',
          'reintentos': 0,
          'next_attempt_at': 0,
          //  Clave nueva: ver el porqué arriba. Sin esto el servidor
          //  contesta con la copia del rechazo y el botón no hace nada.
          'idempotency_key': const Uuid().v4(),
          //  El motivo viejo se borra: si vuelve a fallar, el que quede
          //  tiene que ser el de ESTE intento y no el del anterior.
          'error_mensaje': null,
          'revision_base': ?revisionDeAhora,
        },
        where: 'id = ? AND org_id = ? AND profile_id = ?',
        whereArgs: <Object?>[id, orgId, profileId],
      );
      movidas++;
    }

    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'cola_mutaciones');
    return movidas;
  }

  /// Las órdenes que tienen datos escritos y todavía sin subir.
  Future<List<Map<String, dynamic>>> getDatosDirtyDetalle({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    return await db.rawQuery(
      '''
      SELECT d.orden_id, o.numero, COUNT(*) AS campos
      FROM local_datos_dirty d
      LEFT JOIN local_ordenes o
        ON o.id = d.orden_id AND o.org_id = d.org_id AND o.profile_id = d.profile_id
      WHERE d.org_id = ? AND d.profile_id = ?
      GROUP BY d.orden_id, o.numero
    ''',
      [orgId, profileId],
    );
  }

  /// Las rutas de archivo que esta identidad tiene registradas.
  ///
  /// `confirmadas: true` devuelve solo las que ya viajaron al servidor -- las
  /// únicas que se pueden borrar sin perder nada.
  Future<List<String>> getRutasDeEvidencia({
    required String orgId,
    required String profileId,
    bool? confirmadas,
  }) async {
    final db = await database;
    final filas = await db.query(
      'cola_evidencias',
      columns: ['archivo_path'],
      where: confirmadas == null
          ? 'org_id = ? AND profile_id = ?'
          : 'org_id = ? AND profile_id = ? AND subida_estado '
                '${confirmadas ? '=' : '!='} ?',
      whereArgs: <Object?>[
        orgId,
        profileId,
        if (confirmadas != null) 'confirmada',
      ],
    );
    return filas
        .map((f) => (f['archivo_path'] ?? '').toString())
        .where((r) => r.isNotEmpty)
        .toList();
  }

  /// Toda ruta de archivo registrada, de cualquier identidad.
  ///
  /// Sirve para reconocer un archivo huérfano: uno que está en el disco y que
  /// ninguna fila reclama. Un huérfano no se puede atribuir a nadie, así que
  /// tampoco se puede aislar por identidad; solo borrar.
  Future<Set<String>> getTodasLasRutasDeEvidencia() async {
    final db = await database;
    final filas = await db.query('cola_evidencias', columns: ['archivo_path']);
    return filas
        .map((f) => (f['archivo_path'] ?? '').toString())
        .where((r) => r.isNotEmpty)
        .toSet();
  }

  /// Borra de las cuatro tablas todo lo de una identidad. No toca archivos:
  /// de eso se ocupa quien sí sabe de disco, y en este orden -- primero los
  /// archivos, después las filas que los nombran -- para no dejar huérfanos.
  Future<void> borrarDatosDeIdentidad({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final List<String> tablas = await tablasPorIdentidad();
    await db.transaction((txn) async {
      for (final String tabla in tablas) {
        await txn.delete(
          tabla,
          where: 'org_id = ? AND profile_id = ?',
          whereArgs: [orgId, profileId],
        );
      }
    });
    _notifyChange(orgId: orgId, profileId: profileId, tabla: 'local_ordenes');
  }

  /// Todas las tablas que guardan algo de UNA PERSONA.
  ///
  /// SE DERIVAN DEL ESQUEMA, no de una lista escrita a mano.
  ///
  /// Hasta el 06/10/2026 la purga llevaba ocho nombres a mano, y el esquema ya
  /// tenía doce tablas con `(org_id, profile_id)`: faltaban la cola de
  /// seguimiento, las notificaciones, los materiales de la orden y —la que lo
  /// destapó— la cola de pedidos a bodega. Lo encontró una auditoría
  /// independiente, y el patrón es lo grave: cada tabla nueva lo repite, y el
  /// síntoma es que una rutina que informa «borré tus datos» deja datos.
  ///
  /// Con la lista derivada, una tabla nueva entra sola el día que se crea. La
  /// prueba de la purga puede entonces afirmar sobre TODAS —antes miraba una—.
  Future<List<String>> tablasPorIdentidad() async {
    final db = await database;
    final List<Map<String, Object?>> filas = await db.rawQuery(
      "SELECT name FROM sqlite_master WHERE type = 'table' "
      "AND name NOT LIKE 'sqlite_%'",
    );
    final List<String> conIdentidad = <String>[];
    for (final Map<String, Object?> f in filas) {
      final String tabla = (f['name'] ?? '').toString();
      if (tabla.isEmpty) continue;
      final List<Map<String, Object?>> info =
          await db.rawQuery('PRAGMA table_info($tabla);');
      final Set<String> cols = <String>{
        for (final Map<String, Object?> c in info) (c['name'] ?? '').toString(),
      };
      // Las dos: `org_id` sola la tienen tablas que son de la EMPRESA y no de
      // la persona (el historial del servicio, por ejemplo), y esas no se
      // borran al cambiar de técnico.
      if (cols.contains('org_id') && cols.contains('profile_id')) {
        conIdentidad.add(tabla);
      }
    }
    conIdentidad.sort();
    return conIdentidad;
  }

  /// Borra solo las evidencias ya confirmadas de una identidad.
  ///
  /// Se usa al cerrar sesión con todo sincronizado: la foto ya está en el
  /// servidor, la copia del teléfono no agrega nada y sí es la foto de la
  /// casa de un cliente.
  Future<int> borrarEvidenciasConfirmadas({
    required String orgId,
    required String profileId,
  }) async {
    final db = await database;
    final borradas = await db.delete(
      'cola_evidencias',
      where: 'org_id = ? AND profile_id = ? AND subida_estado = ?',
      whereArgs: [orgId, profileId, 'confirmada'],
    );
    if (borradas > 0) {
      _notifyChange(
        orgId: orgId,
        profileId: profileId,
        tabla: 'cola_evidencias',
      );
    }
    return borradas;
  }

  /// Si el teléfono todavía tiene algo de ESTA orden que no llegó al servidor.
  ///
  /// Conservador a propósito: cuenta todo lo que no terminó en un estado final
  /// de éxito, en cada cola que guarda un `orden_id` —una transición, un dato
  /// editado, una foto, un reporte de seguimiento, un movimiento de material,
  /// un pedido a bodega—. Es la misma idea que `CicloDeVidaLocal.pendientesDe`
  /// para cerrar sesión, aplicada a una orden: lo que no subió no se borra.
  Future<bool> ordenTieneAlgoSinSubir({
    required String orgId,
    required String profileId,
    required String ordenId,
  }) async {
    final db = await database;
    const List<String> consultas = <String>[
      "SELECT 1 FROM cola_mutaciones WHERE org_id = ? AND profile_id = ? "
          "AND orden_id = ? AND estado NOT IN ('sincronizada', 'terminal_404') "
          'LIMIT 1',
      'SELECT 1 FROM local_datos_dirty WHERE org_id = ? AND profile_id = ? '
          'AND orden_id = ? LIMIT 1',
      'SELECT 1 FROM cola_evidencias WHERE org_id = ? AND profile_id = ? '
          "AND orden_id = ? AND subida_estado != 'confirmada' LIMIT 1",
      'SELECT 1 FROM cola_seguimiento WHERE org_id = ? AND profile_id = ? '
          "AND orden_id = ? AND estado != 'sincronizado' LIMIT 1",
      'SELECT 1 FROM cola_movimientos_material WHERE org_id = ? '
          "AND profile_id = ? AND orden_id = ? AND estado != 'confirmado' "
          'LIMIT 1',
      'SELECT 1 FROM cola_pedidos_material WHERE org_id = ? AND profile_id = ? '
          "AND orden_id = ? AND estado != 'enviado' LIMIT 1",
    ];
    for (final String sql in consultas) {
      final List<Map<String, Object?>> filas =
          await db.rawQuery(sql, <Object?>[orgId, profileId, ordenId]);
      if (filas.isNotEmpty) return true;
    }
    return false;
  }

  /// Suelta las órdenes de esta persona que el servidor YA NO LE LISTA: se
  /// las reasignaron —el Supervisor o una persona movió el reparto— o se
  /// borraron  --  27/10/2026, hueco heredado de la fase 2.2 para la 3.1
  /// (SPEC/objetivos/supervisor-arma-la-jornada.md).
  ///
  /// La descarga solo agregaba y actualizaba: una orden que pasaba a otra
  /// cuadrilla se quedaba en este teléfono —con el nombre, la dirección y el
  /// teléfono del cliente— y el técnico la seguía viendo como suya.
  ///
  /// `vistas` TIENE QUE SER EL LISTADO COMPLETO del servidor: quien llama lo
  /// garantiza (sin cortes de red ni tope de páginas). Una orden con algo sin
  /// subir (`ordenTieneAlgoSinSubir`) NO se suelta: la cola la resuelve
  /// primero —un 404 de /acciones/ la da por reasignada— y se suelta en una
  /// vuelta siguiente. Con la orden se van sus copias (materiales, historial,
  /// seguimiento), salvo que otra identidad de este teléfono la siga teniendo.
  ///
  /// Devuelve los ids que soltó.
  Future<List<String>> soltarOrdenesQueYaNoSonMias({
    required String orgId,
    required String profileId,
    required Set<String> vistas,
  }) async {
    final db = await database;
    final List<Map<String, Object?>> locales = await db.query(
      'local_ordenes',
      columns: <String>['id'],
      where: 'org_id = ? AND profile_id = ?',
      whereArgs: <Object?>[orgId, profileId],
    );
    final List<String> soltadas = <String>[];
    for (final Map<String, Object?> fila in locales) {
      final String id = (fila['id'] ?? '').toString();
      if (id.isEmpty || vistas.contains(id)) continue;
      if (await ordenTieneAlgoSinSubir(
        orgId: orgId,
        profileId: profileId,
        ordenId: id,
      )) {
        continue;
      }
      await db.transaction((txn) async {
        await txn.delete(
          'local_ordenes',
          where: 'id = ? AND org_id = ? AND profile_id = ?',
          whereArgs: <Object?>[id, orgId, profileId],
        );
        final List<Map<String, Object?>> otra = await txn.query(
          'local_ordenes',
          columns: <String>['id'],
          where: 'id = ? AND org_id = ?',
          whereArgs: <Object?>[id, orgId],
          limit: 1,
        );
        if (otra.isNotEmpty) return;
        for (final String tabla in const <String>[
          'local_materiales_orden',
          'local_historial_servicio',
          'local_seguimiento',
        ]) {
          await txn.delete(
            tabla,
            where: 'orden_id = ? AND org_id = ?',
            whereArgs: <Object?>[id, orgId],
          );
        }
      });
      soltadas.add(id);
    }
    if (soltadas.isNotEmpty) {
      _notifyChange(orgId: orgId, profileId: profileId, tabla: 'local_ordenes');
    }
    return soltadas;
  }
}

import 'package:campo/core/storage/local_database.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart' show join;
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

/// LA BASE LOCAL v34 (06/12/2026): la ONU antes de enviar a validación.
///
/// Dos columnas nuevas en `local_ordenes` (`pide_activar_onu`, `onu_activada`).
/// El teléfono de un técnico ya tiene una base v33 con órdenes adentro: se
/// prueba que al abrirla con esta versión las columnas aparecen, que las
/// órdenes siguen ahí, y que mientras el servidor no diga nada quedan en nulo
/// —que es «no se exige»—.
void main() {
  sqfliteFfiInit();
  databaseFactory = databaseFactoryFfi;
  const String archivo = 'pruebas_migracion_v34.db';
  LocalDatabase.usarBaseDePruebas(archivo);

  Future<String> ruta() async => join(await databaseFactory.getDatabasesPath(), archivo);

  setUp(() async {
    LocalDatabase.resetForTesting();
    await databaseFactory.deleteDatabase(await ruta());
  });

  tearDown(() async {
    LocalDatabase.resetForTesting();
    await databaseFactory.deleteDatabase(await ruta());
  });

  Future<Set<String>> columnas(Database db) async => <String>{
        for (final Map<String, Object?> c in await db.rawQuery('PRAGMA table_info(local_ordenes);'))
          c['name'] as String,
      };

  test('una base NUEVA nace con las dos columnas', () async {
    final Database db = await LocalDatabase().database;
    expect(await db.getVersion(), greaterThanOrEqualTo(34));
    expect(await columnas(db), containsAll(<String>['pide_activar_onu', 'onu_activada']));
  });

  test('una base v33 CON ÓRDENES se actualiza sin perderlas, y las columnas quedan en nulo', () async {
    //  1. La base de hoy, y una orden adentro.
    final LocalDatabase nueva = LocalDatabase();
    await nueva.upsertOrden(
      orgId: 'org',
      profileId: 'prof',
      ordenData: <String, dynamic>{
        'id': 'ot-1', 'numero': 610, 'estado': 'en_sitio', 'revision': 3,
        'cliente_nombre': 'Cliente de prueba', 'direccion': 'Calle 1',
        'tipo': <String, dynamic>{'nombre': 'Instalación', 'codigo': 'traslado_servicio',
          'schema_version': 1, 'valida_una_persona': true},
        'schema': <String, dynamic>{'campos': <dynamic>[], 'evidencias': <dynamic>[]},
      },
    );
    //  2. Se la deja como estaba en la v33: sin las dos columnas y con ese
    //     número de versión.
    final Database cruda = await nueva.database;
    await cruda.execute('ALTER TABLE local_ordenes DROP COLUMN pide_activar_onu;');
    await cruda.execute('ALTER TABLE local_ordenes DROP COLUMN onu_activada;');
    await cruda.setVersion(33);
    expect(await columnas(cruda), isNot(contains('pide_activar_onu')));
    await cruda.close();
    LocalDatabase.resetForTesting();

    //  3. La abre la app de ahora.
    final LocalDatabase actualizada = LocalDatabase();
    final Database db = await actualizada.database;
    expect(await db.getVersion(), greaterThanOrEqualTo(34));
    expect(await columnas(db), containsAll(<String>['pide_activar_onu', 'onu_activada']));
    final Map<String, dynamic>? fila =
        await actualizada.getOrden(orgId: 'org', profileId: 'prof', id: 'ot-1');
    expect(fila, isNotNull, reason: 'la orden que el técnico tenía sigue ahí');
    expect(fila!['numero'], 610);
    expect(fila['valida_una_persona'], 1, reason: 'y con lo que ya sabía de ella');
    expect(fila['pide_activar_onu'], isNull, reason: 'hasta que el servidor lo diga, no se exige');
    expect(fila['onu_activada'], isNull);

    //  4. Y abrirla otra vez no intenta agregar las columnas de nuevo.
    await db.close();
    LocalDatabase.resetForTesting();
    expect(await columnas(await LocalDatabase().database),
        containsAll(<String>['pide_activar_onu', 'onu_activada']));
  });
}

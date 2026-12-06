import 'package:campo/core/storage/local_database.dart';
import 'package:campo/core/storage/secure_storage_service.dart';
import 'package:campo/features/ejecucion/datos_de_ejecucion.dart';
import 'package:campo/features/ejecucion/onu_antes_de_enviar.dart';
import 'package:campo/features/trabajo/como_se_cierra.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:path/path.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

import 'apoyo/fuente_de_ejecucion_falsa.dart';

/// La fuente real, contra la base de verdad.
///
/// PARA QUÉ ESTA PRUEBA
/// --------------------
/// Separar la pantalla de la base sirve para poder dibujarla con un fixture.
/// Pero un fixture sólo vale si entrega lo mismo que la base: si devolviera
/// los datos "más lindos" —claves en camelCase, JSON ya decodificado— las
/// pruebas pasarían contra una forma que en el teléfono no existe nunca, y la
/// pantalla se rompería justo en producción.
///
/// Acá se carga una orden real desde SQLite con `FuenteLocalDeEjecucion` y se
/// comprueba que lo que sale tiene la misma forma que el fixture y que las
/// reglas derivadas dan el mismo resultado.
///
/// Sin widgets a propósito: mezclar FFI con pruebas de widget en un mismo
/// archivo ya colgó la suite de este proyecto una vez.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  sqfliteFfiInit();
  databaseFactory = databaseFactoryFfi;
  LocalDatabase.usarBaseDePruebas('pruebas_fuente_ejecucion.db');

  const String org = 'org_rapilink';
  const String perfil = 'prof_carlos';

  late LocalDatabase db;

  setUpAll(() async {
    LocalDatabase.resetForTesting();
    await databaseFactory.deleteDatabase(
      join(await databaseFactory.getDatabasesPath(),
          'pruebas_fuente_ejecucion.db'),
    );
  });

  setUp(() async {
    db = LocalDatabase();
    final base = await db.database;
    await base.delete('local_ordenes');
  });

  /// Una orden con la misma plantilla que usa el fixture.
  Future<void> sembrar() async {
    await db.upsertOrden(
      orgId: org,
      profileId: perfil,
      ordenData: <String, dynamic>{
        'id': 'ot-1',
        'numero': 4832,
        'estado': 'en_sitio',
        'cliente_nombre': 'Carlos Gómez Rincón',
        'direccion': 'Cra 45 #12-88, Barrio San José',
        'telefono': '3001234567',
        'revision': 7,
        'tipo': <String, dynamic>{
          'nombre': 'Instalación FTTH',
          'codigo': 'ftth_instalacion',
          'schema_version': 1,
        },
        'schema': <String, dynamic>{
          'campos': FuenteDeEjecucionFalsa.camposTipicos,
          'evidencias': FuenteDeEjecucionFalsa.requisitosTipicos,
        },
      },
    );
  }

  FuenteLocalDeEjecucion fuenteReal() => FuenteLocalDeEjecucion(
        baseLocal: db,
        almacenamiento: _SesionFija(org, perfil),
      );

  group('1. La fuente real entrega lo que la pantalla espera', () {
    test('Carga la orden con su plantilla', () async {
      await sembrar();

      final DatosDeEjecucion? datos = await fuenteReal().cargar('ot-1');

      expect(datos, isNotNull);
      expect(datos!.orgId, org);
      expect(datos.profileId, perfil);
      expect(datos.numeroDeOrden, 4832);
      expect(datos.revision, 7);
      expect(datos.campos, hasLength(4));
      expect(datos.requisitosDeEvidencia, hasLength(3));
    });

    test('Sin identidad no devuelve nada, en vez de una orden vacía', () async {
      await sembrar();

      final DatosDeEjecucion? datos = await FuenteLocalDeEjecucion(
        baseLocal: db,
        almacenamiento: _SesionFija(null, null),
      ).cargar('ot-1');

      expect(datos, isNull);
    });

    test('Con la orden ausente tampoco', () async {
      expect(await fuenteReal().cargar('ot-inexistente'), isNull);
    });

    test('Y no cruza la orden de otra persona', () async {
      await sembrar();

      final DatosDeEjecucion? ajena = await FuenteLocalDeEjecucion(
        baseLocal: db,
        almacenamiento: _SesionFija(org, 'prof_pedro'),
      ).cargar('ot-1');

      expect(ajena, isNull, reason: 'la orden es de otro perfil');
    });
  });

  group('2. La base y el fixture dan el mismo resultado', () {
    test('Las mismas reglas, sobre los mismos datos', () async {
      // Lo que de verdad se compara: que las decisiones que toma la pantalla
      // no cambien según de dónde vinieron los datos.
      await sembrar();

      final DatosDeEjecucion real = (await fuenteReal().cargar('ot-1'))!;
      final DatosDeEjecucion falso =
          (await FuenteDeEjecucionFalsa().cargar('ot-1'))!;

      expect(real.camposObligatoriosSinLlenar,
          falso.camposObligatoriosSinLlenar);
      expect(real.exigeFirma, falso.exigeFirma);
      expect(real.hayFirma, falso.hayFirma);
      expect(real.firmaSinSubir, falso.firmaSinSubir);
      expect(real.cierre.puedeCerrar, falso.cierre.puedeCerrar);
      expect(real.numeroDeOrden, falso.numeroDeOrden);
      expect(real.revision, falso.revision);
    });

    test('Las claves de la fila son las de la base, no versiones amables',
        () async {
      // Si el fixture usara camelCase o JSON ya decodificado, la pantalla se
      // probaría contra algo que en el teléfono no pasa nunca.
      await sembrar();

      final DatosDeEjecucion real = (await fuenteReal().cargar('ot-1'))!;
      final DatosDeEjecucion falso =
          (await FuenteDeEjecucionFalsa().cargar('ot-1'))!;

      for (final String clave in <String>[
        'id',
        'numero',
        'revision',
        'estado',
        'cliente_nombre',
        'formulario_campos_json',
        'formulario_evidencias_json',
      ]) {
        expect(real.orden.containsKey(clave), isTrue,
            reason: 'la base trae $clave');
        expect(falso.orden.containsKey(clave), isTrue,
            reason: 'el fixture tiene que traer $clave igual');
      }

      expect(real.orden['formulario_campos_json'], isA<String>(),
          reason: 'en la base es texto JSON');
      expect(falso.orden['formulario_campos_json'], isA<String>(),
          reason: 'y en el fixture también');
    });
  });

  group('3. Lo que se escribe llega a la base', () {
    test('Un campo guardado se lee de vuelta en la siguiente carga', () async {
      await sembrar();
      final FuenteLocalDeEjecucion fuente = fuenteReal();

      await fuente.guardarCampo(
        orgId: org,
        profileId: perfil,
        ordenId: 'ot-1',
        clave: 'potencia_rx',
        valor: '-18.4',
      );

      final DatosDeEjecucion datos = (await fuente.cargar('ot-1'))!;
      expect(datos.valores['potencia_rx'], '-18.4');
      expect(
        datos.camposObligatoriosSinLlenar,
        isNot(contains('Potencia óptica en el equipo (dBm)')),
        reason: 'ese campo ya está respondido',
      );
    });
  });


  // ------------------------------------------------------------------------
  //  4. SI LA REVISA UNA PERSONA viaja del servidor a la pantalla (27/11/2026).
  //  La OT-501 era `traslado_servicio` y la app lo adivinaba por el código: el
  //  técnico nunca vio el botón para entregar. Se prueba la cadena entera
  //  detalle → base (v32) → fuente → regla, no la regla sola.
  // ------------------------------------------------------------------------
  group('4. Si la revisa una persona llega del detalle a la pantalla', () {
    Future<void> sembrarCon(Object? valida, {FuenteOrden fuente = FuenteOrden.detalle}) =>
        db.upsertOrden(
          orgId: org,
          profileId: perfil,
          fuente: fuente,
          ordenData: <String, dynamic>{
            'id': 'ot-501',
            'numero': 501,
            'estado': 'en_sitio',
            'cliente_nombre': 'Cliente de prueba',
            'direccion': 'Calle 1',
            'revision': 1,
            'tipo': <String, dynamic>{
              'nombre': 'Instalación de fibra',
              'codigo': 'traslado_servicio',
              'schema_version': 1,
              if (fuente == FuenteOrden.detalle) 'labor': 'instalacion',
              'valida_una_persona': ?valida,
            },
            'schema': <String, dynamic>{
              'campos': FuenteDeEjecucionFalsa.camposTipicos,
              'evidencias': FuenteDeEjecucionFalsa.requisitosTipicos,
            },
          },
        );

    test('el detalle dice que sí: queda 1 y la regla lo lee', () async {
      await sembrarCon(true);
      final DatosDeEjecucion datos = (await fuenteReal().cargar('ot-501'))!;
      expect(datos.orden['valida_una_persona'], 1);
      expect(validaUnaPersona(datos.orden), isTrue,
          reason: 'aunque el código de la plantilla no diga «instalacion»');
    });

    test('el detalle dice que no: queda 0 y se finaliza como siempre', () async {
      await sembrarCon(false);
      final DatosDeEjecucion datos = (await fuenteReal().cargar('ot-501'))!;
      expect(datos.orden['valida_una_persona'], 0);
      expect(validaUnaPersona(datos.orden), isFalse);
    });

    test('el listado no lo trae y NO lo borra', () async {
      await sembrarCon(true);
      await sembrarCon(null, fuente: FuenteOrden.listado);
      final DatosDeEjecucion datos = (await fuenteReal().cargar('ot-501'))!;
      expect(datos.orden['valida_una_persona'], 1);
    });
  });

  // ------------------------------------------------------------------------
  //  5. LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACIÓN (06/12/2026). El usuario:
  //  «cómo se hace si el técnico se le olvidó activar la ONU». Se prueba la
  //  cadena entera detalle → base (v34) → fuente → regla, y el aviso «no pude
  //  activarla» de ida y vuelta: lo que se guarda es lo que sube y lo que se
  //  lee al volver a abrir.
  // ------------------------------------------------------------------------
  group('5. La ONU antes de enviar llega del detalle a la regla', () {
    setUp(() async => (await db.database).delete('local_datos_dirty'));

    Future<void> sembrarCon({
      Object? pide,
      Object? activada,
      FuenteOrden fuente = FuenteOrden.detalle,
      Map<String, dynamic>? datosDelServidor,
    }) =>
        db.upsertOrden(
          orgId: org,
          profileId: perfil,
          fuente: fuente,
          ordenData: <String, dynamic>{
            'id': 'ot-onu',
            'numero': 610,
            'estado': 'en_sitio',
            'cliente_nombre': 'Cliente de prueba',
            'direccion': 'Calle 1',
            'revision': 1,
            'tipo': <String, dynamic>{
              'nombre': 'Instalación de fibra',
              'codigo': 'traslado_servicio',
              'schema_version': 1,
              'pide_activar_onu': ?pide,
              'onu_activada': ?activada,
            },
            'schema': <String, dynamic>{
              'campos': FuenteDeEjecucionFalsa.camposTipicos,
              'evidencias': FuenteDeEjecucionFalsa.requisitosTipicos,
            },
            'datos': ?datosDelServidor,
          },
        );

    Future<EstadoDeLaOnu> regla() async {
      final DatosDeEjecucion d = (await fuenteReal().cargar('ot-onu'))!;
      return estadoDeLaOnu(orden: d.orden, valores: d.valores, elBotonSale: true);
    }

    test('el detalle dice que la pide y que no está activada: 1/0, y la regla dice que falta', () async {
      await sembrarCon(pide: true, activada: false);
      final DatosDeEjecucion d = (await fuenteReal().cargar('ot-onu'))!;
      expect(d.orden['pide_activar_onu'], 1);
      expect(d.orden['onu_activada'], 0);
      expect(await regla(), EstadoDeLaOnu.falta);
    });

    test('el detalle dice que ya quedó activada', () async {
      await sembrarCon(pide: true, activada: true);
      expect(await regla(), EstadoDeLaOnu.activada);
    });

    test('un servidor de antes no lo manda: queda nulo y NO se exige', () async {
      await sembrarCon();
      final DatosDeEjecucion d = (await fuenteReal().cargar('ot-onu'))!;
      expect(d.orden['pide_activar_onu'], isNull);
      expect(d.orden['onu_activada'], isNull);
      expect(await regla(), EstadoDeLaOnu.noSePide);
    });

    test('el listado no lo trae y NO lo borra', () async {
      await sembrarCon(pide: true, activada: true);
      await sembrarCon(fuente: FuenteOrden.listado);
      final DatosDeEjecucion d = (await fuenteReal().cargar('ot-onu'))!;
      expect(d.orden['pide_activar_onu'], 1);
      expect(d.orden['onu_activada'], 1);
    });

    test('LA PANTALLA LA VIO ACTIVADA: el teléfono lo recuerda; el próximo detalle es el que manda', () async {
      await sembrarCon(pide: true, activada: false);
      //  La marca de OTRA persona sobre el mismo número de orden no toca esta.
      await fuenteReal().marcarOnuActivada(orgId: org, profileId: 'otro_perfil', ordenId: 'ot-onu');
      expect(await regla(), EstadoDeLaOnu.falta);
      await fuenteReal().marcarOnuActivada(orgId: org, profileId: perfil, ordenId: 'ot-onu');
      expect(await regla(), EstadoDeLaOnu.activada);
      //  Y lo que diga el servidor después reemplaza la marca.
      await sembrarCon(pide: true, activada: false);
      expect(await regla(), EstadoDeLaOnu.falta);
    });

    test('EL AVISO se guarda como un dato de la orden: se lee al volver a abrir y es lo que sube', () async {
      await sembrarCon(pide: true, activada: false);
      final Map<String, dynamic> aviso =
          const AvisoDeOnu(motivo: 'no_aparece', detalle: 'probé 3 veces').comoDato();
      await fuenteReal().guardarCampo(
          orgId: org, profileId: perfil, ordenId: 'ot-onu', clave: claveOnuNoActivada, valor: aviso);

      final DatosDeEjecucion d = (await fuenteReal().cargar('ot-onu'))!;
      expect(d.valores[claveOnuNoActivada], aviso);
      expect(await regla(), EstadoDeLaOnu.avisada);
      expect(await db.getDirtyDatosForSync(orgId: org, profileId: perfil, ordenId: 'ot-onu'),
          <String, dynamic>{claveOnuNoActivada: aviso},
          reason: 'la sincronización manda exactamente esto, con la clave que el servidor conoce');

      //  Quitarlo también viaja: nulo, que el servidor guarda como «sin aviso».
      await fuenteReal().guardarCampo(
          orgId: org, profileId: perfil, ordenId: 'ot-onu', clave: claveOnuNoActivada, valor: null);
      expect(await regla(), EstadoDeLaOnu.falta);
      expect(await db.getDirtyDatosForSync(orgId: org, profileId: perfil, ordenId: 'ot-onu'),
          <String, dynamic>{claveOnuNoActivada: null});
    });

    test('EL AVISO QUE VUELVE DEL SERVIDOR en los datos de la orden sigue contando', () async {
      await sembrarCon(pide: true, activada: false, datosDelServidor: <String, dynamic>{
        claveOnuNoActivada: <String, dynamic>{'motivo': 'sin_senal', 'detalle': ''},
      });
      expect(await regla(), EstadoDeLaOnu.avisada,
          reason: 'ya subió y la cola local está vacía: no se le vuelve a pedir que avise');
      await sembrarCon(pide: true, activada: false,
          datosDelServidor: <String, dynamic>{claveOnuNoActivada: null});
      expect(await regla(), EstadoDeLaOnu.falta);
    });
  });
}

/// Una sesión que devuelve siempre lo mismo, sin tocar el almacenamiento
/// seguro del sistema.
class _SesionFija implements SecureStorageLectura {
  _SesionFija(this._org, this._perfil);

  final String? _org;
  final String? _perfil;

  @override
  Future<String?> getOrgId() async => _org;

  @override
  Future<String?> getProfileId() async => _perfil;
}

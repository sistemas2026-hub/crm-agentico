/// EL CONTRATO MARCA SOLO SU VERIFICACIÓN, Y «COMPROBAR CONEXIÓN» POR PASO
/// (04/12/2026). El usuario: «en contrato quitar el no aplica y el hecho se
/// marque automático al llenar el contrato» y «lo de probar conexión
/// quitarlo». Ver SPEC/objetivos/pasos-de-instalacion-mas-claros.md.
library;

import 'package:campo/core/sync/sync_queue_service.dart';
import 'package:campo/core/theme/app_theme.dart';
import 'package:campo/features/contrato/contrato_screen.dart';
import 'package:campo/features/detalle_orden/acciones_orden.dart';
import 'package:campo/features/detalle_orden/comprobar_conexion.dart';
import 'package:campo/features/ejecucion/ejecucion_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoyo/fuente_de_ejecucion_falsa.dart';

class _Contrato extends ApiDelContrato {
  const _Contrato(this.cuerpo, {this.error});
  final Map<String, dynamic>? cuerpo;
  final String? error;
  @override
  Future<RespuestaDelServidor> leer(String ordenId) async =>
      RespuestaDelServidor(cuerpo: cuerpo, error: error);
}

AccionesOrden _acciones() => AccionesOrden(
      transicionar: ({
        required String ordenId,
        required String nuevoEstadoLocal,
        required String tipoAccion,
        required int revisionBase,
      }) async {},
      sincronizar: () async {},
      medirSenal: (String _) async => MedicionDeSenal(medido: false),
      probarConexion: (String _, int n) async =>
          const ResultadoPing(medido: false, paquetes: <PaqueteDePing>[]),
      refrescarFicha: (String _) async => const ResultadoRefresco(ok: true),
    );

Widget _app(FuenteDeEjecucionFalsa fuente, {ApiDelContrato? contrato}) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: EjecucionScreen(
        ordenId: 'ot-1',
        fuente: fuente,
        acciones: _acciones(),
        apiDelContrato: contrato ?? const _Contrato(<String, dynamic>{'contrato': null}),
        resumenDeSync: const SyncSummary(
          status: SyncStatus.idle, isSyncing: false, hasConnectionError: false,
          mutacionesPendientes: 0, mutacionesConflicto: 0, evidenciasPendientes: 0, datosDirty: 0,
        ),
      ),
    );

void _alta(WidgetTester t) {
  t.view.physicalSize = const Size(1000, 4200);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
}

const Map<String, dynamic> _verifContrato = <String, dynamic>{
  'id': 'contrato_firmado', 'titulo': 'Contrato creado y firmado', 'tipo': 'seleccion',
  'presentacion': 'checklist', 'sin_no_aplica': true, 'se_marca_con': 'contrato',
  'reglas': <String, dynamic>{'required': true, 'options': <String>['Hecho']},
};

FuenteDeEjecucionFalsa _conContrato({List<Map<String, dynamic>> pasos = const <Map<String, dynamic>>[]}) =>
    FuenteDeEjecucionFalsa(
      requisitos: const <Map<String, dynamic>>[],
      campos: <Map<String, dynamic>>[_verifContrato],
      pasos: pasos,
    );

FuenteDeEjecucionFalsa _conPasos(List<String> botonesDelPaso1, List<String> botonesDelPaso2) =>
    FuenteDeEjecucionFalsa(
      requisitos: const <Map<String, dynamic>>[],
      campos: <Map<String, dynamic>>[
        <String, dynamic>{'id': 'a', 'titulo': 'Dato a', 'tipo': 'texto', 'paso': 'paso_1',
          'reglas': <String, dynamic>{'required': false}},
        <String, dynamic>{'id': 'b', 'titulo': 'Dato b', 'tipo': 'texto', 'paso': 'paso_2',
          'reglas': <String, dynamic>{'required': false}},
      ],
      pasos: <Map<String, dynamic>>[
        <String, dynamic>{'id': 'paso_1', 'titulo': 'Uno', 'botones': botonesDelPaso1},
        <String, dynamic>{'id': 'paso_2', 'titulo': 'Dos', 'botones': botonesDelPaso2},
      ],
    );

void main() {
  group('el contrato marca solo su verificación', () {
    testWidgets('con contrato confirmado queda «Hecho»', (WidgetTester t) async {
      _alta(t);
      final FuenteDeEjecucionFalsa f = _conContrato();
      await t.pumpWidget(_app(f, contrato: const _Contrato(<String, dynamic>{
        'contrato': <String, dynamic>{'numero': 'C-1', 'estado': 'firmado'}})));
      await t.pumpAndSettle();
      expect(f.guardados,
          anyElement(equals(<String, dynamic>{'clave': 'contrato_firmado', 'valor': 'Hecho'})));
      expect(find.text('Hecho: el contrato está confirmado'), findsOneWidget);
    });

    testWidgets('sin contrato no se toca, y queda pendiente', (WidgetTester t) async {
      _alta(t);
      final FuenteDeEjecucionFalsa f = _conContrato();
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      expect(f.guardados.where((Map<String, dynamic> g) => g['clave'] == 'contrato_firmado'), isEmpty);
      expect(find.text('Pendiente: se marca solo cuando confirmes el contrato'), findsOneWidget);
    });

    testWidgets('sin señal (la lectura falla) no se toca', (WidgetTester t) async {
      _alta(t);
      final FuenteDeEjecucionFalsa f = _conContrato();
      await t.pumpWidget(_app(f, contrato: const _Contrato(null, error: 'Sin conexión')));
      await t.pumpAndSettle();
      expect(f.guardados.where((Map<String, dynamic> g) => g['clave'] == 'contrato_firmado'), isEmpty);
    });

    testWidgets('un contrato anulado no marca', (WidgetTester t) async {
      _alta(t);
      final FuenteDeEjecucionFalsa f = _conContrato();
      await t.pumpWidget(_app(f, contrato: const _Contrato(<String, dynamic>{
        'contrato': <String, dynamic>{'numero': 'C-1', 'estado': 'anulado'}})));
      await t.pumpAndSettle();
      expect(f.guardados.where((Map<String, dynamic> g) => g['clave'] == 'contrato_firmado'), isEmpty);
    });
  });

  group('«Comprobar conexión» por paso', () {
    testWidgets('con bloques por paso y sin «conexion», no sale (tampoco en el último paso)',
        (WidgetTester t) async {
      _alta(t);
      //  Un solo paso: es el último, donde van los bloques del final.
      await t.pumpWidget(_app(FuenteDeEjecucionFalsa(
        requisitos: const <Map<String, dynamic>>[],
        campos: <Map<String, dynamic>>[
          <String, dynamic>{'id': 'a', 'titulo': 'Dato a', 'tipo': 'texto', 'paso': 'paso_1',
            'reglas': <String, dynamic>{'required': false}},
        ],
        pasos: const <Map<String, dynamic>>[
          <String, dynamic>{'id': 'paso_1', 'titulo': 'Uno', 'botones': <String>['reportar']},
        ],
      )));
      await t.pumpAndSettle();
      expect(find.text('Comprobar conexión'), findsNothing);
    });

    testWidgets('en el paso que la declara, sale', (WidgetTester t) async {
      _alta(t);
      await t.pumpWidget(_app(_conPasos(<String>['conexion'], <String>[])));
      await t.pumpAndSettle();
      expect(find.text('Comprobar conexión'), findsOneWidget);
    });

    testWidgets('declarada en el paso 2, en el paso 1 no sale', (WidgetTester t) async {
      _alta(t);
      await t.pumpWidget(_app(_conPasos(<String>['reportar'], <String>['conexion'])));
      await t.pumpAndSettle();
      expect(find.text('Comprobar conexión'), findsNothing);
    });

    testWidgets('sin bloques por paso, sale donde siempre', (WidgetTester t) async {
      _alta(t);
      await t.pumpWidget(_app(_conContrato()));
      await t.pumpAndSettle();
      expect(find.text('Comprobar conexión'), findsOneWidget);
    });
  });
}

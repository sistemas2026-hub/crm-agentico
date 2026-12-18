/// ACTIVAR LA ONU (26/11/2026). El recuadro del paso de la instalación.
library;

import 'package:campo/core/theme/app_theme.dart';
import 'package:campo/features/ejecucion/onu_antes_de_enviar.dart';
import 'package:campo/features/ejecucion/widgets/activar_onu.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Api extends ApiDeLaOnu {
  _Api({this.encendido = true, this.vlan = 300, this.ultima, this.errorDeBusqueda,
      this.apareceTras = 0});

  final bool encendido;
  final int? vlan;
  Map<String, dynamic>? ultima;
  final String? errorDeBusqueda;

  /// Cuántas búsquedas del serial bueno contestan «no espera» antes de que la
  /// red la vea: la ONU recién conectada.
  int apareceTras;
  final List<String?> buscados = <String?>[];
  final List<List<String>> pedidos = <List<String>>[];
  int preguntas = 0;

  @override
  Future<Map<String, dynamic>> estado(String ordenId, {String? serial}) async {
    if (serial == null) {
      preguntas++;
      //  A la segunda pregunta, el pedido ya quedó.
      if (ultima != null && ultima!['en_vuelo'] == true && preguntas > 2) {
        ultima = <String, dynamic>{...ultima!, 'estado': 'activada', 'en_vuelo': false,
          'olt': '3', 'placa': '3', 'puerto': '6'};
      }
      return <String, dynamic>{'encendido': encendido, 'ultima': ultima, 'onu': null};
    }
    buscados.add(serial);
    if (errorDeBusqueda != null) {
      return <String, dynamic>{'encendido': encendido, 'ultima': null, 'onu': null,
        'error': errorDeBusqueda};
    }
    if (serial == 'FHTT12345678' && apareceTras > 0) {
      apareceTras--;
      return <String, dynamic>{'encendido': encendido, 'ultima': null,
        'onu': <String, dynamic>{'estado': 'no_espera'}};
    }
    if (serial != 'FHTT12345678') {
      return <String, dynamic>{'encendido': encendido, 'ultima': null,
        'onu': <String, dynamic>{'estado': 'no_espera'}};
    }
    return <String, dynamic>{'encendido': encendido, 'ultima': null, 'onu': <String, dynamic>{
      'estado': 'esperando', 'olt': '3', 'placa': '3', 'puerto': '6', 'tipo': 'FD714GS1-R850',
      'zonas': <String>['SAN VICENTE', 'VILLA ADELA 2'], 'zona_sugerida': 'VILLA ADELA 2',
      'vlan': vlan, 'servidor': 'CORTE 30 - SERVIDOR 1'}};
  }

  @override
  Future<Map<String, dynamic>> activar(String ordenId, String serial, String zona) async {
    pedidos.add(<String>[serial, zona]);
    ultima = <String, dynamic>{'estado': 'pedida', 'en_vuelo': true, 'olt': '', 'placa': '',
      'puerto': ''};
    return <String, dynamic>{'activacion': ultima};
  }
}

Widget _app(_Api api, {List<String> seriales = const <String>['PRE-0001', 'FHTT12345678']}) =>
    MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: SingleChildScrollView(
          child: ActivarOnu(ordenId: 'ot-1', seriales: seriales, api: api,
              cadaCuanto: const Duration(milliseconds: 20), vueltas: 20,
              esperaEntreBusquedas: const Duration(milliseconds: 30), busquedas: 3),
        ),
      ),
    );

/// La búsqueda encuentra la ONU YA ACTIVADA en la red. Buscar solo lee: no
/// queda ningún pedido (`ultima` sigue nula).
class _ApiYaActivada extends ApiDeLaOnu {
  @override
  Future<Map<String, dynamic>> estado(String ordenId, {String? serial}) async => <String, dynamic>{
        'encendido': true,
        'ultima': null,
        'onu': serial == null ? null : <String, dynamic>{'estado': 'ya_estaba'},
      };
}

/// El recuadro como lo monta la pantalla desde el 06/12/2026: cuenta cómo
/// quedó cada pedido y ofrece «No pude activarla».
class _Oido {
  final List<String> estados = <String>[];
  final List<String> yaActivadas = <String>[];
  int noPude = 0;
  int quitar = 0;
}

Widget _appConSalida(ApiDeLaOnu api, _Oido oido,
        {AvisoDeOnu? aviso, List<String> seriales = const <String>['PRE-0001', 'FHTT12345678']}) =>
    MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: SingleChildScrollView(
          child: ActivarOnu(ordenId: 'ot-1', seriales: seriales, api: api,
              cadaCuanto: const Duration(milliseconds: 20), vueltas: 20,
              esperaEntreBusquedas: const Duration(milliseconds: 30), busquedas: 3,
              alSaberElEstado: oido.estados.add,
              alEncontrarlaYaActivada: oido.yaActivadas.add,
              aviso: aviso,
              alNoPoder: () => oido.noPude++,
              alQuitarElAviso: () => oido.quitar++),
        ),
      ),
    );

void _alto(WidgetTester t) {
  t.view.physicalSize = const Size(900, 2400);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
}

void main() {
  testWidgets('BUSCA con cada valor del paso hasta que la red reconoce uno, y ACTIVA con la zona sugerida',
      (WidgetTester t) async {
    _alto(t);
    final _Api api = _Api();
    await t.pumpWidget(_app(api));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();

    expect(api.buscados, <String>['PRE-0001', 'FHTT12345678'],
        reason: 'el precinto no es una ONU; el serial sí');
    expect(find.text('OLT 3 · placa 3 · puerto 6'), findsOneWidget);
    expect(find.text('VILLA ADELA 2'), findsOneWidget, reason: 'la zona sugerida, ya elegida');
    expect(find.text('VLAN 300, la del servidor CORTE 30 - SERVIDOR 1.'), findsOneWidget);

    await t.tap(find.text('Activar ONU'));
    await t.pump();
    expect(api.pedidos, <List<String>>[<String>['FHTT12345678', 'VILLA ADELA 2']]);
    expect(find.textContaining('Activando la ONU'), findsOneWidget);
    for (int i = 0; i < 10; i++) {
      await t.pump(const Duration(milliseconds: 25));
    }
    await t.pumpAndSettle();
    expect(find.text('ONU activada en la red (OLT 3 · placa 3 · puerto 6).'), findsOneWidget);
    expect(find.text('ACTIVADA'), findsOneWidget, reason: 'la pastilla escribe en mayúsculas');
  });

  testWidgets('SIN VLAN del servidor, o APAGADO, no deja activar y dice por qué', (WidgetTester t) async {
    _alto(t);
    await t.pumpWidget(_app(_Api(vlan: null)));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();
    expect(find.textContaining('Falta la VLAN del servidor'), findsOneWidget);
    FilledButton boton = t.widget<FilledButton>(find.byWidgetPredicate((Widget w) => w is FilledButton));
    expect(boton.onPressed, isNull);

    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(_app(_Api(encendido: false)));
    await t.pumpAndSettle();
    expect(find.textContaining('no encendió «Activar ONU»'), findsOneWidget);
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();
    boton = t.widget<FilledButton>(find.byWidgetPredicate((Widget w) => w is FilledButton));
    expect(boton.onPressed, isNull);
  });

  testWidgets('si NINGÚN valor espera, lo dice; y sin serial escrito, pide escribirlo', (WidgetTester t) async {
    _alto(t);
    final _Api nadie = _Api();
    await t.pumpWidget(_app(nadie, seriales: <String>['OTRO-1234']));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pump();
    for (int i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 30));
    }
    await t.pumpAndSettle();
    expect(nadie.buscados, <String>['OTRO-1234', 'OTRO-1234', 'OTRO-1234'],
        reason: 'busca sola las veces que tiene, y ahí para');
    expect(find.textContaining('no aparece esperando autorización'), findsOneWidget);
    expect(find.text('Activar ONU'), findsNothing);

    await t.pumpWidget(const SizedBox());
    final _Api api = _Api();
    await t.pumpWidget(_app(api, seriales: const <String>[]));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();
    expect(find.textContaining('Primero escribe o escanea el serial'), findsOneWidget);
    expect(api.buscados, isEmpty);
  });

  testWidgets('LA ONU RECIÉN CONECTADA: si no aparece, sigue buscando sola y la encuentra',
      (WidgetTester t) async {
    _alto(t);
    final _Api api = _Api(apareceTras: 1);
    await t.pumpWidget(_app(api, seriales: const <String>['FHTT12345678']));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pump();
    await t.pump();
    expect(find.textContaining('sigo buscando (2 de 3)'), findsOneWidget);
    await t.pump(const Duration(milliseconds: 40));
    await t.pumpAndSettle();
    expect(api.buscados, <String>['FHTT12345678', 'FHTT12345678'],
        reason: 'la segunda vez ya está, sin que el técnico vuelva a tocar');
    expect(find.text('OLT 3 · placa 3 · puerto 6'), findsOneWidget);
    expect(find.textContaining('sigo buscando'), findsNothing);
  });

  testWidgets('un error del servidor (sin contrato) se dice tal cual', (WidgetTester t) async {
    _alto(t);
    await t.pumpWidget(_app(_Api(errorDeBusqueda: 'Primero crea el contrato: de ahí salen el nombre.')));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();
    expect(find.text('Primero crea el contrato: de ahí salen el nombre.'), findsOneWidget);
  });

  testWidgets('al abrir, muestra cómo quedó el último pedido', (WidgetTester t) async {
    _alto(t);
    await t.pumpWidget(_app(_Api(ultima: <String, dynamic>{'estado': 'por_revisar', 'en_vuelo': false,
      'detalle': 'Que la oficina la mire en SmartOLT.', 'olt': '', 'placa': '', 'puerto': ''})));
    await t.pumpAndSettle();
    expect(find.text('Que la oficina la mire en SmartOLT.'), findsOneWidget);
    expect(find.text('REVISAR'), findsOneWidget);
    expect(find.text('Volver a buscar'), findsOneWidget);
  });

  // ------------------------------------------------------------------------
  //  «NO PUDE ACTIVARLA» (06/12/2026). La orden no se envía a validación sin
  //  activar la ONU; este recuadro ofrece la salida y le cuenta a la pantalla
  //  cómo quedó cada pedido. Ver `onu_antes_de_enviar.dart`.
  // ------------------------------------------------------------------------
  testWidgets('NO PUDE ACTIVARLA: se ofrece mientras no esté activada, y deja de ofrecerse al activarla',
      (WidgetTester t) async {
    _alto(t);
    final _Api api = _Api();
    final _Oido oido = _Oido();
    await t.pumpWidget(_appConSalida(api, oido));
    await t.pumpAndSettle();
    expect(oido.estados, isEmpty, reason: 'sin ningún pedido todavía no hay nada que contar');

    await t.tap(find.text('No pude activarla'));
    await t.pump();
    expect(oido.noPude, 1);

    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();
    expect(find.text('No pude activarla'), findsOneWidget, reason: 'encontrada, pero sin activar todavía');
    await t.tap(find.text('Activar ONU'));
    await t.pump();
    expect(oido.estados, <String>['pedida']);
    expect(find.text('No pude activarla'), findsNothing, reason: 'se está activando: se espera');
    for (int i = 0; i < 10; i++) {
      await t.pump(const Duration(milliseconds: 25));
    }
    await t.pumpAndSettle();
    expect(oido.estados.last, 'activada', reason: 'la pantalla se entera de que quedó activada');
    expect(find.text('No pude activarla'), findsNothing);
    expect(oido.yaActivadas, isEmpty);
  });

  testWidgets('EL CONTROL: sin la salida conectada, el recuadro es el de siempre', (WidgetTester t) async {
    _alto(t);
    await t.pumpWidget(_app(_Api()));
    await t.pumpAndSettle();
    expect(find.text('No pude activarla'), findsNothing);
  });

  testWidgets('AL ABRIR con la ONU ya activada, se lo cuenta a la pantalla sin tocar nada',
      (WidgetTester t) async {
    _alto(t);
    final _Oido oido = _Oido();
    await t.pumpWidget(_appConSalida(
        _Api(ultima: <String, dynamic>{'estado': 'activada', 'en_vuelo': false, 'olt': '3', 'placa': '3',
          'puerto': '6'}),
        oido));
    await t.pumpAndSettle();
    expect(oido.estados, <String>['activada']);
    expect(find.text('No pude activarla'), findsNothing);
  });

  testWidgets('UN PEDIDO FALLIDO se cuenta como fallido y la salida sigue ahí', (WidgetTester t) async {
    _alto(t);
    final _Oido oido = _Oido();
    await t.pumpWidget(_appConSalida(
        _Api(ultima: <String, dynamic>{'estado': 'fallida', 'en_vuelo': false, 'olt': '', 'placa': '',
          'puerto': ''}),
        oido));
    await t.pumpAndSettle();
    expect(oido.estados, <String>['fallida']);
    expect(find.text('No pude activarla'), findsOneWidget);
  });

  testWidgets('YA AVISÓ: dice lo avisado y deja cambiarlo o quitarlo', (WidgetTester t) async {
    _alto(t);
    final _Oido oido = _Oido();
    await t.pumpWidget(_appConSalida(_Api(), oido, aviso: const AvisoDeOnu(motivo: 'sin_senal')));
    await t.pumpAndSettle();
    expect(
        find.text('Le avisaste a la oficina que no pudiste activarla: No hay señal en el sitio. '
            'Si después sí puedes, actívala igual.'),
        findsOneWidget);
    expect(find.text('No pude activarla'), findsNothing);
    expect(find.text('Buscar la ONU en la red'), findsOneWidget, reason: 'avisar no le quita el botón de activar');
    await t.tap(find.text('Cambiar el motivo'));
    await t.tap(find.text('Quitar el aviso'));
    await t.pump();
    expect(oido.noPude, 1);
    expect(oido.quitar, 1);
  });

  testWidgets('LA BÚSQUEDA LA ENCUENTRA YA ACTIVADA: avisa con el serial y no ofrece «No pude»',
      (WidgetTester t) async {
    _alto(t);
    final _Oido oido = _Oido();
    await t.pumpWidget(_appConSalida(_ApiYaActivada(), oido, seriales: const <String>['FHTT12345678']));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();
    expect(find.text('Esta ONU ya está activada en la red.'), findsOneWidget);
    expect(oido.yaActivadas, <String>['FHTT12345678']);
    expect(oido.estados, isEmpty, reason: 'buscar solo lee: en el servidor no quedó ningún pedido');
    expect(find.text('No pude activarla'), findsNothing);
    expect(find.text('La oficina lo ve al revisar la instalación.'), findsOneWidget);
  });
}

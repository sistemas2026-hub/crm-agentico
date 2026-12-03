/// EL CENSO DE UNA CAJA LLENA (02/12/2026). Lo que ve y hace el técnico: el
/// servidor decide el veredicto; la app lo muestra, deja usar solo un puerto
/// libre, y no pierde lo anotado sin señal.
library;

import 'package:campo/core/theme/app_theme.dart';
import 'package:campo/features/censo_de_caja/censo_de_caja.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// El servidor falso: contesta lo que se le diga y anota lo que se le pidió.
class _ApiFalsa extends ApiDelCenso {
  _ApiFalsa({this.disponible = true, this.sinSenal = false});

  bool? disponible;
  bool sinSenal;
  final List<Map<String, dynamic>> pedidos = <Map<String, dynamic>>[];
  final List<String> usadas = <String>[];
  int lecturas = 0;

  static const Map<String, dynamic> _listo = <String, dynamic>{
    'id': 'c1', 'caja': 'CTO 2', 'estado': 'listo', 'estado_etiqueta': 'Listo',
    'pon_de_la_caja': 'Puerto PON de la caja: OLT-X7 · tarjeta 1 · puerto 3',
    'precintos': <Map<String, dynamic>>[
      <String, dynamic>{'id': 'l1', 'precinto': '9429', 'veredicto': 'libre',
        'veredicto_etiqueta': 'Libre', 'motivo': 'Es de un cliente cancelado: puedes usar este puerto.',
        'aviso': '', 'usada': false},
      <String, dynamic>{'id': 'l2', 'precinto': '0123', 'veredicto': 'ocupado',
        'veredicto_etiqueta': 'Ocupado', 'motivo': 'Es de un cliente con servicio: no lo toques.',
        'aviso': 'Este precinto figura en otro puerto de la OLT: revisa que esté bien leído.',
        'usada': false},
      <String, dynamic>{'id': 'l3', 'precinto': '7777', 'veredicto': 'revisar',
        'veredicto_etiqueta': 'Lo revisa la oficina', 'motivo': 'Lo revisa la oficina.', 'usada': false},
    ],
  };

  @override
  Future<Map<String, dynamic>> leer(String ordenId) async {
    lecturas++;
    if (sinSenal) return <String, dynamic>{'error': 'Sin señal.'};
    //  La primera lectura después de pedir todavía consulta; la segunda, listo.
    final Map<String, dynamic>? censo = pedidos.isEmpty
        ? null
        : (lecturas < 3
            ? <String, dynamic>{..._listo, 'estado': 'consultando', 'precintos': <dynamic>[]}
            : Map<String, dynamic>.from(_listo));
    return <String, dynamic>{'disponible': disponible, 'censo': censo};
  }

  @override
  Future<Map<String, dynamic>> pedir(String ordenId, String caja, List<String> precintos) async {
    if (sinSenal) return <String, dynamic>{'error': 'Sin señal. Lo anotado sigue aquí.'};
    pedidos.add(<String, dynamic>{'caja': caja, 'precintos': precintos});
    return <String, dynamic>{
      'censo': <String, dynamic>{..._listo, 'estado': 'consultando', 'precintos': <dynamic>[]},
    };
  }

  bool usarFalla = false;

  @override
  Future<Map<String, dynamic>> usar(String ordenId, String lineaId) async {
    if (usarFalla) return <String, dynamic>{'error': 'Ese puerto ya no está libre.'};
    usadas.add(lineaId);
    return <String, dynamic>{'precinto': <String, dynamic>{'id': lineaId, 'usada': true}};
  }
}

Widget _app(Widget hijo) => MaterialApp(theme: AppTheme.lightTheme, home: Scaffold(body: hijo));

Future<void> _anotar(WidgetTester t) async {
  await t.enterText(find.widgetWithText(TextField, 'Caja'), 'CTO 2');
  for (final String p in <String>['9429', '0123', '7777']) {
    await t.enterText(find.widgetWithText(TextField, 'Precinto'), p);
    await t.tap(find.text('Agregar'));
    await t.pump();
  }
}

void main() {
  testWidgets('ANOTA, CONSULTA y muestra el veredicto del servidor; tal cual se anotó', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa();
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero)));
    await _anotar(t);
    await t.tap(find.text('Consultar los precintos'));
    await t.pumpAndSettle();
    expect(api.pedidos.single, <String, dynamic>{'caja': 'CTO 2', 'precintos': <String>['9429', '0123', '7777']},
        reason: 'el 0 de adelante viaja: «0123» no es «123»');
    expect(find.text('Precinto 9429 · Libre'), findsOneWidget);
    expect(find.text('Precinto 0123 · Ocupado'), findsOneWidget);
    expect(find.text('Precinto 7777 · Lo revisa la oficina'), findsOneWidget);
    expect(find.text('Usar este puerto'), findsOneWidget, reason: 'solo el libre se puede usar');
  });

  testWidgets('EL PON DE LA CAJA y el AVISO del precinto que no cuadra (03/12/2026)',
      (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa();
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero)));
    await _anotar(t);
    await t.tap(find.text('Consultar los precintos'));
    await t.pumpAndSettle();
    expect(find.text('Puerto PON de la caja: OLT-X7 · tarjeta 1 · puerto 3'), findsOneWidget);
    expect(find.text('Este precinto figura en otro puerto de la OLT: revisa que esté bien leído.'),
        findsOneWidget, reason: 'solo en el precinto que lo trae; un aviso vacío no se dibuja');
  });

  testWidgets('USAR un puerto libre, y después no ofrece otro', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa();
    int avisos = 0;
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero,
        alUsarPuerto: () => avisos++)));
    await _anotar(t);
    await t.tap(find.text('Consultar los precintos'));
    await t.pumpAndSettle();
    await t.tap(find.text('Usar este puerto'));
    await t.pumpAndSettle();
    expect(api.usadas, <String>['l1']);
    expect(find.text('Usaste este puerto.'), findsOneWidget);
    expect(find.text('Usar este puerto'), findsNothing);
    expect(avisos, 1, reason: 'el formulario se entera: «¿Hay puerto?» pasa a Sí');
  });

  testWidgets('si USAR falla, el formulario NO se entera', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa()..usarFalla = true;
    int avisos = 0;
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero,
        alUsarPuerto: () => avisos++)));
    await _anotar(t);
    await t.tap(find.text('Consultar los precintos'));
    await t.pumpAndSettle();
    await t.tap(find.text('Usar este puerto'));
    await t.pumpAndSettle();
    expect(avisos, 0);
    expect(find.text('Usaste este puerto.'), findsNothing);
  });

  testWidgets('SIN SEÑAL lo dice y no borra lo anotado', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa(sinSenal: true);
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero)));
    await _anotar(t);
    await t.tap(find.text('Consultar los precintos'));
    await t.pumpAndSettle();
    expect(find.textContaining('Sin señal'), findsOneWidget);
    for (final String p in <String>['9429', '0123', '7777']) {
      expect(find.widgetWithText(InputChip, p), findsOneWidget);
    }
  });

  testWidgets('sin caja o sin precintos no consulta', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa();
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero)));
    await t.tap(find.text('Consultar los precintos'));
    await t.pump();
    expect(find.text('Anota la caja, o marca «La caja no tiene marca».'), findsOneWidget);
    await t.enterText(find.widgetWithText(TextField, 'Caja'), 'CTO 2');
    await t.tap(find.text('Consultar los precintos'));
    await t.pump();
    expect(find.text('Anota al menos un precinto.'), findsOneWidget);
    expect(api.pedidos, isEmpty);
  });

  testWidgets('LA CAJA SIN MARCA: no se escribe nada y viaja «Sin marca»', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa();
    await t.pumpWidget(_app(CensoDeCajaPantalla(ordenId: 'ot-1', api: api, espera: Duration.zero)));
    await t.enterText(find.widgetWithText(TextField, 'Caja'), 'algo viejo');
    await t.tap(find.byKey(const Key('caja-sin-marca')));
    await t.pump();
    expect(t.widget<TextField>(find.widgetWithText(TextField, 'Caja')).enabled, isFalse,
        reason: 'con la casilla, la caja no se escribe');
    expect(find.textContaining('lo revisa la oficina'), findsOneWidget);
    await t.enterText(find.widgetWithText(TextField, 'Precinto'), '7004');
    await t.tap(find.text('Agregar'));
    await t.pump();
    await t.tap(find.text('Consultar los precintos'));
    await t.pumpAndSettle();
    expect(api.pedidos.single['caja'], cajaSinMarca,
        reason: 'lo escrito antes de marcar la casilla no viaja');
  });

  testWidgets('el recuadro del paso: apagado, sin saber, o disponible', (WidgetTester t) async {
    //  Una clave por variante: sin ella Flutter reusa el estado de la anterior.
    await t.pumpWidget(_app(CensoDeCaja(key: UniqueKey(), ordenId: 'ot-1', api: _ApiFalsa(disponible: false))));
    await t.pumpAndSettle();
    expect(find.textContaining('no tiene el censo de caja encendido'), findsOneWidget);
    expect(find.text('Hacer el censo de la caja'), findsNothing);

    await t.pumpWidget(_app(CensoDeCaja(key: UniqueKey(), ordenId: 'ot-1', api: _ApiFalsa(disponible: null))));
    await t.pumpAndSettle();
    expect(find.textContaining('No se pudo saber'), findsOneWidget, reason: 'no saber no es «apagado»');

    await t.pumpWidget(_app(CensoDeCaja(key: UniqueKey(), ordenId: 'ot-1', api: _ApiFalsa())));
    await t.pumpAndSettle();
    expect(find.text('Hacer el censo de la caja'), findsOneWidget);
  });
}

/// LA FOTO COTEJA LO ESCRITO: EL PRECINTO (04/12/2026). El dato que la
/// plantilla marca «precinto del cliente» avisa si no coincide con su foto, y
/// «Usar el de la foto» lo guarda por el mismo camino que una tecla. Ver
/// SPEC/objetivos/cotejo-foto-datos.md.
library;

import 'package:campo/features/ejecucion/campo_del_formulario.dart';
import 'package:campo/features/ejecucion/widgets/formulario_de_campo.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

const Map<String, dynamic> _precinto = <String, dynamic>{
  'id': 'precinto', 'titulo': 'Precinto', 'tipo': 'texto',
  'al_proveedor': 'precinto_del_cliente', 'reglas': <String, dynamic>{'required': true},
};
const Map<String, dynamic> _otroTexto = <String, dynamic>{
  'id': 'observacion', 'titulo': 'Observación', 'tipo': 'texto',
  'reglas': <String, dynamic>{'required': false},
};

class _Banco {
  final Map<String, dynamic> valores = <String, dynamic>{};
  final Map<String, TextEditingController> controladores = <String, TextEditingController>{};
  final List<MapEntry<String, dynamic>> guardados = <MapEntry<String, dynamic>>[];
}

Widget _montar(_Banco b, {required List<Map<String, dynamic>> campos, String? textoDelPrecinto}) {
  for (final Map<String, dynamic> c in campos) {
    b.controladores.putIfAbsent(
        c['id'] as String, () => TextEditingController(text: (b.valores[c['id']] ?? '').toString()));
  }
  return MaterialApp(
    home: Scaffold(
      body: StatefulBuilder(
        builder: (BuildContext context, StateSetter setState) => SingleChildScrollView(
          child: FormularioDeCampo(
            campos: CampoDelFormulario.normalizar(campos, b.valores),
            valores: b.valores,
            controladores: b.controladores,
            mostrarDatosFuturos: false,
            textoDelPrecinto: textoDelPrecinto,
            alCambiar: (String clave, dynamic valor) => setState(() {
              b.valores[clave] = valor;
              b.guardados.add(MapEntry<String, dynamic>(clave, valor));
            }),
          ),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('el cero de adelante: la foto dice 0514, «Usar» lo guarda', (WidgetTester t) async {
    final _Banco b = _Banco()..valores['precinto'] = '514';
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_precinto],
        textoDelPrecinto: 'PRECINTO 0514'));
    expect(find.text('El precinto de la foto dice 0514'), findsOneWidget);
    await t.tap(find.text('Usar el de la foto'));
    await t.pumpAndSettle();
    expect(b.controladores['precinto']!.text, '0514');
    expect(b.guardados.last, isA<MapEntry<String, dynamic>>()
        .having((MapEntry<String, dynamic> e) => e.key, 'clave', 'precinto')
        .having((MapEntry<String, dynamic> e) => e.value, 'valor', '0514'));
    expect(find.text('Coincide con la foto'), findsOneWidget);
  });

  testWidgets('coincide: lo dice', (WidgetTester t) async {
    final _Banco b = _Banco()..valores['precinto'] = '0514';
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_precinto],
        textoDelPrecinto: 'PRECINTO 0514'));
    expect(find.text('Coincide con la foto'), findsOneWidget);
  });

  testWidgets('«Dejar el mío» lo esconde', (WidgetTester t) async {
    final _Banco b = _Banco()..valores['precinto'] = '514';
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_precinto],
        textoDelPrecinto: 'PRECINTO 0514'));
    await t.tap(find.text('Dejar el mío'));
    await t.pumpAndSettle();
    expect(find.text('El precinto de la foto dice 0514'), findsNothing);
  });

  testWidgets('una foto NUEVA del precinto olvida el «Dejar el mío» (revisión final)',
      (WidgetTester t) async {
    final _Banco b = _Banco()..valores['precinto'] = '514';
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_precinto],
        textoDelPrecinto: 'PRECINTO 0514'));
    await t.tap(find.text('Dejar el mío'));
    await t.pumpAndSettle();
    expect(find.text('El precinto de la foto dice 0514'), findsNothing);
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_precinto],
        textoDelPrecinto: 'OTRA FOTO\nPRECINTO 0514'));
    expect(find.text('El precinto de la foto dice 0514'), findsOneWidget);
  });

  testWidgets('sin foto del precinto, nada', (WidgetTester t) async {
    final _Banco b = _Banco()..valores['precinto'] = '514';
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_precinto]));
    expect(find.textContaining('foto'), findsNothing);
  });

  testWidgets('un dato de texto que no es el precinto, nada', (WidgetTester t) async {
    final _Banco b = _Banco()..valores['observacion'] = '514';
    await t.pumpWidget(_montar(b, campos: <Map<String, dynamic>>[_otroTexto],
        textoDelPrecinto: 'PRECINTO 0514'));
    expect(find.textContaining('foto'), findsNothing);
  });
}

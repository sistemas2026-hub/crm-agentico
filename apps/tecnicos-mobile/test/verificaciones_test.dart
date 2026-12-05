/// LAS VERIFICACIONES COMO LAS DECLARA LA PLANTILLA (04/12/2026). El usuario,
/// con la orden de instalación: un solo botón «Informado», sin «No aplica»,
/// el equipo configurado como checklist de cuatro que se marca solo, y el
/// contrato que se marca solo. Ver SPEC/objetivos/pasos-de-instalacion-mas-claros.md.
library;

import 'package:campo/features/ejecucion/campo_del_formulario.dart';
import 'package:campo/features/ejecucion/widgets/formulario_de_campo.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> _verificacion(String id, {Map<String, dynamic> extra = const <String, dynamic>{},
        List<String> opciones = const <String>['Hecho', 'No aplica']}) =>
    <String, dynamic>{
      'id': id, 'titulo': 'Verificación $id', 'tipo': 'seleccion', 'presentacion': 'checklist',
      'ayuda': 'Ayuda de $id', 'reglas': <String, dynamic>{'required': true, 'options': opciones},
      ...extra,
    };

const List<String> _cuatro = <String>[
  'WAN configurada', 'WiFi configurado', 'Acceso remoto activo', 'Clave de acceso cambiada'];

class _Banco {
  final Map<String, dynamic> valores = <String, dynamic>{};
  final List<MapEntry<String, dynamic>> guardados = <MapEntry<String, dynamic>>[];
}

Widget _montar(_Banco b, List<Map<String, dynamic>> campos) => MaterialApp(
      home: Scaffold(
        body: StatefulBuilder(
          builder: (BuildContext context, StateSetter setState) => SingleChildScrollView(
            child: FormularioDeCampo(
              campos: CampoDelFormulario.normalizar(campos, b.valores),
              valores: b.valores,
              controladores: <String, TextEditingController>{},
              mostrarDatosFuturos: false,
              alCambiar: (String clave, dynamic valor) => setState(() {
                b.valores[clave] = valor;
                b.guardados.add(MapEntry<String, dynamic>(clave, valor));
              }),
            ),
          ),
        ),
      ),
    );

void main() {
  testWidgets('sin claves nuevas: «Hecho» y «No aplica», como siempre', (WidgetTester t) async {
    await t.pumpWidget(_montar(_Banco(), <Map<String, dynamic>>[_verificacion('a')]));
    expect(find.text('Hecho'), findsOneWidget);
    expect(find.text('No aplica'), findsOneWidget);
  });

  testWidgets('un solo botón «Informado» que guarda «Hecho»', (WidgetTester t) async {
    final _Banco b = _Banco();
    await t.pumpWidget(_montar(b, <Map<String, dynamic>>[
      _verificacion('informado', opciones: <String>['Hecho'],
          extra: <String, dynamic>{'sin_no_aplica': true, 'texto_del_boton': 'Informado'}),
    ]));
    expect(find.text('No aplica'), findsNothing);
    expect(find.text('Hecho'), findsNothing);
    await t.tap(find.text('Informado'));
    await t.pump();
    expect(b.guardados.single.value, 'Hecho');
    expect(find.byIcon(Icons.check), findsOneWidget, reason: 'el elegido lleva ✓');
  });

  testWidgets('lista de cuatro: tres no guardan nada, la cuarta guarda «Hecho»', (WidgetTester t) async {
    final _Banco b = _Banco();
    await t.pumpWidget(_montar(b, <Map<String, dynamic>>[
      _verificacion('equipo', opciones: <String>['Hecho'],
          extra: <String, dynamic>{'sin_no_aplica': true, 'lista': _cuatro}),
    ]));
    //  Numerados como los pidió el usuario: «1. wan configurada 2. …».
    expect(find.text('1. WAN configurada'), findsOneWidget);
    for (final String item in _cuatro.take(3)) {
      await t.tap(find.textContaining(item));
      await t.pump();
    }
    expect(b.guardados, isEmpty);
    await t.tap(find.textContaining(_cuatro.last));
    await t.pump();
    expect(b.guardados.single.key, 'equipo');
    expect(b.guardados.single.value, 'Hecho');
  });

  testWidgets('ya «Hecho»: la lista se ve entera marcada y no se desarma', (WidgetTester t) async {
    final _Banco b = _Banco()..valores['equipo'] = 'Hecho';
    await t.pumpWidget(_montar(b, <Map<String, dynamic>>[
      _verificacion('equipo', opciones: <String>['Hecho'],
          extra: <String, dynamic>{'sin_no_aplica': true, 'lista': _cuatro}),
    ]));
    final Iterable<Checkbox> casillas = t.widgetList<Checkbox>(find.byType(Checkbox));
    expect(casillas.length, 4);
    expect(casillas.every((Checkbox c) => c.value == true), isTrue);
    await t.tap(find.textContaining(_cuatro.first));
    await t.pump();
    expect(b.guardados, isEmpty, reason: 'un «Hecho» vacío el servidor lo rechazaría');
  });

  testWidgets('se marca sola con el contrato: sin botones, dice qué espera', (WidgetTester t) async {
    final _Banco b = _Banco();
    await t.pumpWidget(_montar(b, <Map<String, dynamic>>[
      _verificacion('contrato', opciones: <String>['Hecho'],
          extra: <String, dynamic>{'sin_no_aplica': true, 'se_marca_con': 'contrato'}),
    ]));
    expect(find.text('Pendiente: se marca solo cuando confirmes el contrato'), findsOneWidget);
    expect(find.text('Hecho'), findsNothing);
    b.valores['contrato'] = 'Hecho';
    await t.pumpWidget(_montar(b, <Map<String, dynamic>>[
      _verificacion('contrato', opciones: <String>['Hecho'],
          extra: <String, dynamic>{'sin_no_aplica': true, 'se_marca_con': 'contrato'}),
    ]));
    expect(find.text('Hecho: el contrato está confirmado'), findsOneWidget);
  });

  testWidgets('la ayuda va ANTES de los botones', (WidgetTester t) async {
    await t.pumpWidget(_montar(_Banco(), <Map<String, dynamic>>[_verificacion('a')]));
    final double yAyuda = t.getTopLeft(find.text('Ayuda de a')).dy;
    final double yBoton = t.getTopLeft(find.text('Hecho')).dy;
    expect(yAyuda, lessThan(yBoton));
  });
}

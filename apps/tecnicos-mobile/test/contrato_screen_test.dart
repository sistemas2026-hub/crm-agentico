// EL CONTRATO DEL CLIENTE, DESDE LA APP (13/11/2026).
//
// Lo que se afirma: los datos del cliente llegan prellenados de la solicitud;
// el botón no se habilita sin servidor y sin firma; sin señal lo dice y no
// encola nada; lo que se manda al servidor lleva lo que el técnico corrigió,
// el servidor elegido y la firma como PNG.
import 'dart:convert';

import 'package:campo/core/storage/ubicacion_de_captura.dart';
import 'package:campo/features/contrato/contrato_screen.dart';
import 'package:campo/features/ejecucion/widgets/firma_del_cliente.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _ApiFalsa extends ApiDelContrato {
  _ApiFalsa({this.lectura, this.errorDeLectura});

  final Map<String, dynamic>? lectura;
  final String? errorDeLectura;
  Map<String, dynamic>? enviado;
  int lecturas = 0;
  final List<int> zonasPedidas = <int>[];

  @override
  Future<Map<String, dynamic>> ipsLibres(String ordenId, int idZona) async {
    zonasPedidas.add(idZona);
    //  Desde el 26/11/2026 la app no las pide: la IP la asigna el servidor.
    //  Se anota igual, para afirmar que no se llama.
    return <String, dynamic>{'libres': const <dynamic>[], 'motivo': 'sin pool'};
  }

  @override
  Future<RespuestaDelServidor> leer(String ordenId) async {
    lecturas++;
    if (errorDeLectura != null) return RespuestaDelServidor(error: errorDeLectura);
    return RespuestaDelServidor(cuerpo: lectura);
  }

  @override
  Future<RespuestaDelServidor> firmar(String ordenId, Map<String, dynamic> cuerpo) async {
    enviado = cuerpo;
    return RespuestaDelServidor(cuerpo: <String, dynamic>{
      'contrato': <String, dynamic>{
        'numero': 'C-2026-000301',
        'estado': 'firmado',
        'cliente': cuerpo['cliente'],
        'plan': cuerpo['plan'],
        'servidor': <String, dynamic>{'id_zona': cuerpo['id_zona'], 'nombre': 'SERVIDOR 2'},
      },
    });
  }
}

Map<String, dynamic> _borrador() => <String, dynamic>{
      'contrato': null,
      'borrador': <String, dynamic>{
        'origen': 'solicitud',
        'cliente': <String, dynamic>{
          'nombre': 'Laura', 'apellido': 'Gómez', 'tipo_documento': 'CC',
          'numero_documento': '1043000000', 'telefono': '3000000000',
          'correo': '', 'direccion': 'Cra 21 # 45-12', 'barrio': 'Villa Estadio',
        },
        'plan': 'Fibra 300 Mb',
        'autorizaciones': <String, dynamic>{'habeas_data': true, 'centrales_de_riesgo': true},
      },
      'servidores': <Map<String, dynamic>>[
        <String, dynamic>{'id_zona': 20053, 'nombre': 'SERVIDOR 1'},
        <String, dynamic>{'id_zona': 20061, 'nombre': 'SERVIDOR 2'},
      ],
      'condiciones_cargadas': true,
    };

/// Un teléfono alto: la lista se construye perezosa y el botón del fondo no
/// existe si no entra en pantalla.
void _telefonoAlto(WidgetTester t) {
  t.view.physicalSize = const Size(1080, 5200);
  t.view.devicePixelRatio = 2.6;
  addTearDown(t.view.reset);
}

Widget _montar(ApiDelContrato api) => MaterialApp(
      home: ContratoScreen(ordenId: 'o-1', titulo: 'OT #301', api: api),
    );

FilledButton _boton(WidgetTester t) =>
    t.widget<FilledButton>(find.byWidgetPredicate((Widget w) => w is FilledButton));

//  EL SERVIDOR DE HOY (26/11/2026): el plan del ticket ya reconocido, la lista
//  de planes con sus servidores y el del corte, y SOLO el servidor del corte.
Map<String, dynamic> _conPlanes({String plan = 'PLAN FAMILIA', Object? gps}) {
  final Map<String, dynamic> l = _borrador();
  final Map<String, dynamic> b = l['borrador'] as Map<String, dynamic>;
  b['plan'] = plan;
  b['plan_del_ticket'] = 'FAMILIA 200MB - \$89.900';
  b['autorizaciones'] = null;
  b['tipo_documento'] = 'CC';
  (b['cliente'] as Map<String, dynamic>)['tipo_documento'] = '';
  b['gps'] = gps;
  b['servidor_sugerido'] = 20061;
  //  Todos los del plan, el del corte primero (26/11/2026: «en la parte de
  //  corte no deja escoger»).
  l['servidores'] = <Map<String, dynamic>>[
    <String, dynamic>{'id_zona': 20061, 'nombre': 'SERVIDOR 2'},
    <String, dynamic>{'id_zona': 20053, 'nombre': 'SERVIDOR 1'},
  ];
  l['planes'] = <Map<String, dynamic>>[
    <String, dynamic>{
      'nombre': 'PLAN FAMILIA',
      'servidores': <Map<String, dynamic>>[
        <String, dynamic>{'id_zona': 20053, 'nombre': 'SERVIDOR 1'},
        <String, dynamic>{'id_zona': 20061, 'nombre': 'SERVIDOR 2'},
      ],
      'servidor_sugerido': 20061,
    },
    <String, dynamic>{
      'nombre': 'PLAN SABANA',
      'servidores': <Map<String, dynamic>>[
        <String, dynamic>{'id_zona': 32278, 'nombre': 'SERVIDOR 3'},
      ],
      'servidor_sugerido': null,
    },
    //  Repetido a proposito: el menu de Flutter se cae con dos valores
    //  iguales, y la app tiene que quedarse con el primero.
    <String, dynamic>{
      'nombre': 'PLAN FAMILIA',
      'servidores': <Map<String, dynamic>>[],
      'servidor_sugerido': null,
    },
    <String, dynamic>{
      'nombre': 'PLAN HOGAR',
      'servidores': <Map<String, dynamic>>[
        <String, dynamic>{'id_zona': 20053, 'nombre': 'SERVIDOR 1'},
        <String, dynamic>{'id_zona': 20061, 'nombre': 'SERVIDOR 2'},
      ],
      'servidor_sugerido': null,
    },
  ];
  return l;
}

Future<void> _firmar(WidgetTester t) async {
  await t.drag(find.byType(LienzoDeFirma), const Offset(140, -40));
  await t.pump();
  await t.runAsync(() async {
    await t.tap(find.text('Crear el contrato'));
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });
  await t.pumpAndSettle();
}

Future<void> _elegirPlan(WidgetTester t, String nombre) async {
  await t.tap(find.byType(DropdownButtonFormField<String>));
  await t.pumpAndSettle();
  await t.tap(find.text(nombre).last);
  await t.pumpAndSettle();
}

void main() {
  setUp(() {
    UbicacionDeCaptura.overrideParaPruebas =
        () async => <String, dynamic>{'lat': 10.9108, 'lng': -74.8186, 'precision_m': 6};
  });
  tearDown(() => UbicacionDeCaptura.overrideParaPruebas = null);

  // ========================================================================
  //  LA DIRECCION IP  --  14/11/2026, y desde el 26/11/2026 la asigna el
  //  sistema: «sería mejor si el sistema le indica la IP al contrato sin que
  //  tenga que elegir el técnico».
  // ========================================================================
  testWidgets('LA IP NO SE ELIGE: no se piden direcciones, no viaja ninguna, y se dice quién la pone',
      (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(lectura: _borrador());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();
    await t.tap(find.text('SERVIDOR 2'));
    await t.pumpAndSettle();
    expect(find.text('Se asigna al firmar'), findsOneWidget);
    await _firmar(t);
    expect(api.zonasPedidas, isEmpty, reason: 'la app ya no pide la lista de libres');
    expect(api.enviado!.containsKey('ip'), isFalse, reason: 'la elige el servidor al firmar');
  });

  testWidgets('DEL TICKET (27/11/2026): sale «Del ticket», no «Sin solicitud»', (WidgetTester t) async {
    //  Sin solicitud, el servidor llena el contrato con el cliente escrito en
    //  el ticket de la instalación. La app 1.0.33 lo mostraba como «Sin
    //  solicitud» con los datos ya puestos.
    _telefonoAlto(t);
    final Map<String, dynamic> l = _borrador();
    (l['borrador'] as Map<String, dynamic>)['origen'] = 'ticket';
    await t.pumpWidget(_montar(_ApiFalsa(lectura: l)));
    await t.pumpAndSettle();
    expect(find.text('DEL TICKET'), findsOneWidget, reason: 'la insignia va en mayúsculas');
    expect(find.text('SIN SOLICITUD'), findsNothing);
    expect(find.textContaining('Viene del ticket'), findsOneWidget);

    //  El control: sin solicitud ni ticket, sigue diciéndolo.
    (l['borrador'] as Map<String, dynamic>)['origen'] = 'orden';
    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(_montar(_ApiFalsa(lectura: l)));
    await t.pumpAndSettle();
    expect(find.text('SIN SOLICITUD'), findsOneWidget);
  });

  testWidgets('sin señal lo dice, y Reintentar vuelve a preguntar', (WidgetTester t) async {
    final _ApiFalsa api = _ApiFalsa(errorDeLectura: 'Sin señal: el contrato no se creó.');
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();
    expect(find.text('Necesitas señal para el contrato'), findsOneWidget);
    await t.tap(find.text('Reintentar'));
    await t.pumpAndSettle();
    expect(api.lecturas, 2);
  });

  testWidgets('los datos llegan de la solicitud, y sin servidor ni firma no se crea',
      (WidgetTester t) async {
    _telefonoAlto(t);
    await t.pumpWidget(_montar(_ApiFalsa(lectura: _borrador())));
    await t.pumpAndSettle();
    expect(find.text('Laura'), findsOneWidget);
    expect(find.text('1043000000'), findsOneWidget);
    expect(find.textContaining('Lo llenó el cliente'), findsOneWidget);
    expect(_boton(t).onPressed, isNull, reason: 'falta servidor y firma');
    expect(find.textContaining('el servidor'), findsOneWidget);
    expect(find.textContaining('la firma del cliente'), findsOneWidget);
  });

  testWidgets('un contrato ya firmado se muestra, no el formulario', (WidgetTester t) async {
    final Map<String, dynamic> l = _borrador()
      ..['borrador'] = null
      ..['contrato'] = <String, dynamic>{
        'numero': 'C-2026-000301', 'estado': 'firmado',
        'cliente': <String, dynamic>{'nombre': 'Laura'}, 'plan': 'Fibra 300 Mb',
        'servidor': <String, dynamic>{'nombre': 'SERVIDOR 1'},
      };
    await t.pumpWidget(_montar(_ApiFalsa(lectura: l)));
    await t.pumpAndSettle();
    expect(find.text('Contrato firmado'), findsOneWidget);
    expect(find.text('N.º C-2026-000301'), findsOneWidget);
    expect(find.text('Crear el contrato'), findsNothing);
  });

  testWidgets('firmar manda lo corregido, el servidor elegido y la firma en PNG',
      (WidgetTester t) async {
    _telefonoAlto(t);

    final _ApiFalsa api = _ApiFalsa(lectura: _borrador());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();

    //  El técnico corrige la cédula con el documento delante.
    await t.enterText(find.widgetWithText(TextField, 'Documento'), '1043000001');
    await t.tap(find.text('SERVIDOR 2'));
    await t.pump();

    await t.drag(find.byType(LienzoDeFirma), const Offset(140, -40));
    await t.pump();
    expect(_boton(t).onPressed, isNotNull);

    await t.runAsync(() async {
      await t.tap(find.text('Crear el contrato'));
      await Future<void>.delayed(const Duration(milliseconds: 300));
    });
    await t.pumpAndSettle();

    final Map<String, dynamic> e = api.enviado!;
    expect(e['id_zona'], 20061);
    expect((e['cliente'] as Map)['numero_documento'], '1043000001');
    expect((e['cliente'] as Map)['nombre'], 'Laura');
    expect(e['plan'], 'Fibra 300 Mb');
    expect(e['gps'], isNotNull);
    final List<int> png = base64Decode(e['firma_png_base64'] as String);
    expect(png.sublist(0, 4), <int>[0x89, 0x50, 0x4E, 0x47], reason: 'la firma va como PNG');
    expect(find.text('Contrato firmado'), findsOneWidget);
  });

  // ========================================================================
  //  LO QUE PIDIÓ EL USUARIO AL PROBARLO EN EL TELÉFONO  --  26/11/2026
  // ========================================================================
  testWidgets('sin «CC» pegado al número, y sin las casillas de habeas data',
      (WidgetTester t) async {
    _telefonoAlto(t);
    //  El servidor viejo todavía manda el tipo y las autorizaciones: la app
    //  nueva no los dibuja igual.
    await t.pumpWidget(_montar(_ApiFalsa(lectura: _borrador())));
    await t.pumpAndSettle();
    final TextField doc = t.widget<TextField>(find.widgetWithText(TextField, 'Documento'));
    expect(doc.decoration?.prefixText, isNull);
    //  Nombre arriba y apellido abajo, a todo el ancho (26/11/2026).
    final Offset nombre = t.getTopLeft(find.widgetWithText(TextField, 'Nombre'));
    final Offset apellido = t.getTopLeft(find.widgetWithText(TextField, 'Apellido'));
    expect(apellido.dy, greaterThan(nombre.dy));
    expect(apellido.dx, nombre.dx);
    expect(find.textContaining('Habeas'), findsNothing);
    expect(find.textContaining('Centrales de riesgo'), findsNothing);
  });

  testWidgets('las coordenadas del ticket se ven; sin ellas, se dice qué se guarda',
      (WidgetTester t) async {
    _telefonoAlto(t);
    await t.pumpWidget(_montar(_ApiFalsa(
        lectura: _conPlanes(gps: <String, dynamic>{'lat': 10.9108, 'lng': -74.8186}))));
    await t.pumpAndSettle();
    expect(find.text('10.910800, -74.818600'), findsOneWidget);
    expect(find.text('COORDENADAS · DEL TICKET'), findsOneWidget);

    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(_montar(_ApiFalsa(lectura: _conPlanes())));
    await t.pumpAndSettle();
    expect(find.text('Del teléfono, al firmar'), findsOneWidget);
    expect(textoDeCoordenadas(<String, dynamic>{'lat': '10.91', 'lng': '-74.81'}), '10.91, -74.81',
        reason: 'también si llegan como texto');
    expect(textoDeCoordenadas(<String, dynamic>{'lat': null, 'lng': 1}), '');
  });

  testWidgets('LAS COORDENADAS SE CORRIGEN con el GPS y VIAJAN; sin corregir, no viajan',
      (WidgetTester t) async {
    _telefonoAlto(t);
    //  El control primero: sin tocar nada, mandan las del ticket (no viajan).
    final _ApiFalsa sinTocar = _ApiFalsa(
        lectura: _conPlanes(gps: <String, dynamic>{'lat': 10.5, 'lng': -74.5}));
    await t.pumpWidget(_montar(sinTocar));
    await t.pumpAndSettle();
    await _firmar(t);
    expect(sinTocar.enviado!.containsKey('coordenadas'), isFalse);

    await t.pumpWidget(const SizedBox());
    final _ApiFalsa api = _ApiFalsa(
        lectura: _conPlanes(gps: <String, dynamic>{'lat': 10.5, 'lng': -74.5}));
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();
    await t.tap(find.text('Donde estoy'));
    await t.pumpAndSettle();
    expect(find.text('COORDENADAS · CORREGIDAS POR TI'), findsOneWidget);
    expect(find.text('10.910800, -74.818600'), findsOneWidget);
    await _firmar(t);
    expect(api.enviado!['coordenadas'], <String, dynamic>{'lat': 10.9108, 'lng': -74.8186});
  });

  testWidgets('EL MAPA: se abre en el punto que hay, y «Usar esta ubicación» lo deja corregido',
      (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(
        lectura: _conPlanes(gps: <String, dynamic>{'lat': 10.5, 'lng': -74.5}));
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();
    await t.tap(find.text('Elegir en el mapa'));
    await t.pumpAndSettle();
    expect(find.text('Dónde queda la casa'), findsOneWidget);
    expect(find.text('10.500000, -74.500000'), findsWidgets, reason: 'abre donde estaba el punto');
    await t.tap(find.text('Usar esta ubicación'));
    await t.pumpAndSettle();
    expect(find.text('COORDENADAS · CORREGIDAS POR TI'), findsOneWidget);
    await _firmar(t);
    expect(api.enviado!['coordenadas'], <String, dynamic>{'lat': 10.5, 'lng': -74.5});
  });

  testWidgets('EL PLAN ES UN MENÚ y el servidor del corte llega MARCADO, con los demás a la mano',
      (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(lectura: _conPlanes());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();

    expect(find.byType(DropdownButtonFormField<String>), findsOneWidget);
    expect(find.widgetWithText(TextField, 'Plan'), findsNothing, reason: 'el plan no se teclea');
    expect(find.text('PLAN FAMILIA'), findsOneWidget);
    expect(find.text('SERVIDOR 2'), findsOneWidget);
    expect(find.text('SERVIDOR 1'), findsOneWidget, reason: 'el corte se puede cambiar');
    expect(find.text('SERVIDOR · MARCADO POR EL CORTE DEL TICKET'), findsOneWidget);
    await _firmar(t);
    expect(api.enviado!['id_zona'], 20061, reason: 'sin tocar nada, va el del corte');
  });

  testWidgets('EL CORTE SE PUEDE CAMBIAR: tocar otro servidor lo elige', (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(lectura: _conPlanes());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();
    await t.tap(find.text('SERVIDOR 1'));
    await t.pumpAndSettle();
    expect(find.text('ELIGE EL SERVIDOR'), findsOneWidget, reason: 'ya no es el del corte');
    await _firmar(t);
    expect(api.enviado!['id_zona'], 20053);
  });

  testWidgets('cambiar de plan deja los servidores DE ESE PLAN, y marca el del corte si lo tiene',
      (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(lectura: _conPlanes());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();

    //  Un plan con un solo servidor: queda ese, asignado.
    await _elegirPlan(t, 'PLAN SABANA');
    expect(find.text('SERVIDOR 3'), findsOneWidget);
    expect(find.text('SERVIDOR 2'), findsNothing);

    //  Un plan con dos servidores y sin el del corte: el técnico elige.
    await _elegirPlan(t, 'PLAN HOGAR');
    expect(find.text('SERVIDOR 1'), findsOneWidget);
    expect(find.text('SERVIDOR 2'), findsOneWidget);
    expect(find.textContaining('el servidor'), findsOneWidget, reason: 'falta elegirlo');

    //  Vuelve al de antes: otra vez marcado el del corte.
    await _elegirPlan(t, 'PLAN FAMILIA');
    expect(find.text('SERVIDOR · MARCADO POR EL CORTE DEL TICKET'), findsOneWidget);

    await _firmar(t);
    expect(api.zonasPedidas, isEmpty);
    expect(api.enviado!['plan'], 'PLAN FAMILIA');
    expect(api.enviado!['id_zona'], 20061);
  });

  testWidgets('un plan del ticket que no está en la lista queda SIN ELEGIR, con lo que decía',
      (WidgetTester t) async {
    _telefonoAlto(t);
    await t.pumpWidget(_montar(_ApiFalsa(lectura: _conPlanes(plan: 'familia 200 megas'))));
    await t.pumpAndSettle();
    expect(find.text('Elige el plan'), findsOneWidget);
    expect(find.textContaining('En el ticket dice: «FAMILIA 200MB'), findsOneWidget);
    expect(find.textContaining('Falta el plan'), findsOneWidget);
  });

  // ========================================================================
  //  A NOMBRE DE OTRA PERSONA  --  26/11/2026. El usuario: «cuando el técnico
  //  llegue y el contrato se hace a nombre de otra persona, pero los otros
  //  datos siguen igual: solo cambiarían el nombre, el apellido y la cédula».
  // ========================================================================
  testWidgets('A NOMBRE DE OTRA PERSONA: cambian nombre y documento, lo demás sigue, y autoriza AL FIRMAR',
      (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(lectura: _conOtroTitular());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();

    await t.tap(find.text('A nombre de otra persona'));
    await t.pumpAndSettle();
    expect(find.text('OTRA PERSONA'), findsOneWidget, reason: 'la pastilla escribe en mayúsculas');
    String texto(String etiqueta) =>
        t.widget<TextField>(find.widgetWithText(TextField, etiqueta)).controller!.text;
    expect(texto('Nombre'), '', reason: 'los de la solicitud son de otra persona');
    expect(texto('Documento'), '');
    expect(texto('Teléfono'), '3000000000', reason: 'lo demás sigue igual');
    expect(texto('Dirección'), 'Cra 21 # 45-12');

    await t.enterText(find.widgetWithText(TextField, 'Nombre'), 'Carlos');
    await t.enterText(find.widgetWithText(TextField, 'Apellido'), 'Pérez Díaz');
    await t.enterText(find.widgetWithText(TextField, 'Documento'), '72111222');
    await t.tap(find.text('SERVIDOR 2'));
    await t.drag(find.byType(LienzoDeFirma), const Offset(140, -40));
    await t.pump();
    //  SIN CASILLAS (el usuario, 04/12/2026: «quitar los botones de
    //  autorización y consulta de datos»; eligió la leyenda al firmar). Las
    //  dos se leen arriba de la firma, y firmar es aceptarlas.
    expect(find.byType(Checkbox), findsNothing);
    expect(find.text('Al firmar, esta persona:'), findsOneWidget);
    expect(find.textContaining('el tratamiento de sus datos'), findsOneWidget);
    expect(find.textContaining('centrales de riesgo'), findsOneWidget);
    expect(find.textContaining('que la persona autorice sus datos'), findsNothing);
    expect(_boton(t).onPressed, isNotNull, reason: 'no hay nada que tocar para autorizar');
    await t.runAsync(() async {
      await t.tap(find.text('Crear el contrato'));
      await Future<void>.delayed(const Duration(milliseconds: 300));
    });
    await t.pumpAndSettle();

    final Map<String, dynamic> e = api.enviado!;
    expect(e['titular'], 'otro');
    expect(e['autorizaciones'], <String, bool>{'habeas_data': true, 'centrales_de_riesgo': true});
    final Map<dynamic, dynamic> c = e['cliente'] as Map<dynamic, dynamic>;
    expect(<dynamic>[c['nombre'], c['apellido'], c['numero_documento']],
        <String>['Carlos', 'Pérez Díaz', '72111222']);
    expect(c['tipo_documento'], 'Cédula de ciudadanía');
    expect(c['telefono'], '3000000000');
  });

  testWidgets('«Volver a los datos de la solicitud» deja todo como estaba y no manda titular',
      (WidgetTester t) async {
    _telefonoAlto(t);
    final _ApiFalsa api = _ApiFalsa(lectura: _conOtroTitular());
    await t.pumpWidget(_montar(api));
    await t.pumpAndSettle();
    await t.tap(find.text('A nombre de otra persona'));
    await t.pumpAndSettle();
    await t.enterText(find.widgetWithText(TextField, 'Nombre'), 'Carlos');
    await t.tap(find.text('Volver a los datos de la solicitud'));
    await t.pumpAndSettle();
    expect(t.widget<TextField>(find.widgetWithText(TextField, 'Nombre')).controller!.text, 'Laura');
    expect(find.textContaining('el tratamiento de sus datos'), findsNothing);

    await t.tap(find.text('SERVIDOR 2'));
    await _firmar(t);
    expect(api.enviado!.containsKey('titular'), isFalse);
    expect(api.enviado!.containsKey('autorizaciones'), isFalse);
    expect((api.enviado!['cliente'] as Map)['numero_documento'], '1043000000');
  });

  testWidgets('un SERVIDOR VIEJO, que no dice qué pedirle a otra persona, no ofrece el botón',
      (WidgetTester t) async {
    _telefonoAlto(t);
    await t.pumpWidget(_montar(_ApiFalsa(lectura: _borrador())));
    await t.pumpAndSettle();
    expect(find.text('A nombre de otra persona'), findsNothing);
  });

  testWidgets('cambiar la cédula SIN decir «otra persona» lo advierte; la misma con puntos no',
      (WidgetTester t) async {
    _telefonoAlto(t);
    await t.pumpWidget(_montar(_ApiFalsa(lectura: _conOtroTitular())));
    await t.pumpAndSettle();
    expect(find.textContaining('no es el documento de la solicitud'), findsNothing);
    await t.enterText(find.widgetWithText(TextField, 'Documento'), '72111222');
    await t.pump();
    expect(find.textContaining('no es el documento de la solicitud'), findsOneWidget);
    await t.enterText(find.widgetWithText(TextField, 'Documento'), '1.043.000.000');
    await t.pump();
    expect(find.textContaining('no es el documento de la solicitud'), findsNothing);
  });

  test('mismoDocumento: puntos y espacios no hacen otra cédula', () {
    expect(mismoDocumento('1.043.000.000', '1043000000'), isTrue);
    expect(mismoDocumento('ab 123', 'AB123'), isTrue);
    expect(mismoDocumento('1043000001', '1043000000'), isFalse);
  });

  // ========================================================================
  //  LA FOTO COTEJA LO ESCRITO  --  04/12/2026. El usuario: «que al momento
  //  de montar la foto corrija o rectifique que estén bien escritos los
  //  datos». Avisa y el técnico elige: nunca corrige solo, nunca frena.
  // ========================================================================
  group('cotejo con las fotos', () {
    //  Lo que el teléfono leyó de cada foto, ya leído.
    const String cedulaBuena = 'REPUBLICA DE COLOMBIA\nNUMERO 1.043.000.000\nGOMEZ\nLAURA';
    const String reciboBueno = 'FACTURA ENERGIA\nDIRECCION CARRERA 21 NO 45 12 VILLA ESTADIO';

    Widget montarConFotos(ApiDelContrato api, Map<String, String> fotos) => MaterialApp(
          home: ContratoScreen(
              ordenId: 'o-1', titulo: 'OT #301', api: api, textoParaCotejar: () async => fotos),
        );

    //  EL TITULAR ELEGIDO ANTES DE LA CÉDULA (04/12/2026). El usuario: «si es a
    //  nombre de otra persona se monta la cédula y lee los datos y genere el
    //  precontrato con esos nuevos datos».
    const String cedulaDeOtro = 'REPUBLICA DE COLOMBIA\nNUMERO 72.111.222\nPEREZ DIAZ\nAPELLIDOS\n'
        'CARLOS ANDRES\nNOMBRES';
    Widget montarParaOtro(ApiDelContrato api, Map<String, String> fotos) => MaterialApp(
          home: ContratoScreen(ordenId: 'o-1', titulo: 'OT #301', api: api,
              textoParaCotejar: () async => fotos, empezarConOtraPersona: true),
        );
    String texto(WidgetTester t, String etiqueta) =>
        t.widget<TextField>(find.widgetWithText(TextField, etiqueta)).controller!.text;

    testWidgets('elegido «otra persona»: abre así y trae los datos leídos de la cédula',
        (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: _conOtroTitular()),
          <String, String>{'documento': cedulaDeOtro}));
      await t.pumpAndSettle();
      expect(find.text('OTRA PERSONA'), findsOneWidget);
      expect(texto(t, 'Nombre'), 'CARLOS ANDRES');
      expect(texto(t, 'Apellido'), 'PEREZ DIAZ');
      expect(texto(t, 'Documento'), '72111222');
      expect(texto(t, 'Teléfono'), '3000000000', reason: 'lo demás sigue siendo de la solicitud');
      expect(find.text('Leído de la cédula: revisalo'), findsOneWidget);
      //  REVISIÓN FINAL: lo leído de la foto, comparado contra la misma foto,
      //  siempre «coincide». Ese verde no confirma nada y tapa el «revisalo».
      expect(find.text('Coincide con la cédula'), findsNothing);
    });

    testWidgets('elegido «otra persona»: si el técnico cambia lo leído, la foto sí lo coteja',
        (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: _conOtroTitular()),
          <String, String>{'documento': cedulaDeOtro}));
      await t.pumpAndSettle();
      await t.enterText(find.widgetWithText(TextField, 'Documento'), '72111223');
      await t.pumpAndSettle();
      expect(find.text('La cédula dice 72111222'), findsOneWidget);
    });

    testWidgets('elegido «otra persona»: volver a la solicitud apaga el «revisalo»',
        (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: _conOtroTitular()),
          <String, String>{'documento': cedulaDeOtro}));
      await t.pumpAndSettle();
      await t.tap(find.text('Volver a los datos de la solicitud'));
      await t.pumpAndSettle();
      //  Y de vuelta a «otra persona»: los campos quedan vacíos, y el aviso
      //  de lo leído no puede seguir diciendo que hay algo que revisar.
      await t.tap(find.text('A nombre de otra persona'));
      await t.pumpAndSettle();
      expect(texto(t, 'Nombre'), '');
      expect(find.text('Leído de la cédula: revisalo'), findsNothing);
    });

    //  REVISIÓN FINAL (04/12/2026): con la firma en WispHub no se firma en el
    //  teléfono. Lo que se acepta, se acepta al confirmar, delante del técnico.
    testWidgets('firma en WispHub: la leyenda dice «al confirmar», no «al firmar»', (WidgetTester t) async {
      _telefonoAlto(t);
      final Map<String, dynamic> l = _conOtroTitular()..['firma_en_el_proveedor'] = true;
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: l), <String, String>{}));
      await t.pumpAndSettle();
      expect(find.text('Al confirmar el contrato, esta persona:'), findsOneWidget);
      expect(find.text('Al firmar, esta persona:'), findsNothing);
    });

    //  1.0.46 (04/12/2026): en campo, nombre y apellido salieron vacíos y no
    //  había cómo saber qué leyó el teléfono. Ahora se ve, en el teléfono.
    testWidgets('«Ver lo que se leyó de las fotos» muestra el texto de cada foto', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: _conOtroTitular()), <String, String>{
        'documento': cedulaDeOtro, 'direccion': 'Dirección:  KR 1 CL 2 - 3',
      }));
      await t.pumpAndSettle();
      await t.tap(find.text('Ver lo que se leyó de las fotos'));
      await t.pumpAndSettle();
      expect(find.text('Cédula'), findsOneWidget);
      expect(find.text(cedulaDeOtro), findsOneWidget);
      expect(find.text('Recibo'), findsOneWidget);
      expect(find.text('Dirección:  KR 1 CL 2 - 3'), findsOneWidget);
    });

    testWidgets('sin fotos leídas no hay nada que ver', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: _conOtroTitular()), <String, String>{}));
      await t.pumpAndSettle();
      expect(find.text('Ver lo que se leyó de las fotos'), findsNothing);
    });

    testWidgets('elegido «otra persona» sin foto: abre así, vacío para escribir', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarParaOtro(_ApiFalsa(lectura: _conOtroTitular()), <String, String>{}));
      await t.pumpAndSettle();
      expect(find.text('OTRA PERSONA'), findsOneWidget);
      expect(texto(t, 'Nombre'), '');
      expect(find.text('Leído de la cédula: revisalo'), findsNothing);
    });

    testWidgets('todo coincide: lo dice, sin botones', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()),
          <String, String>{'documento': cedulaBuena, 'direccion': reciboBueno}));
      await t.pumpAndSettle();
      expect(find.text('Coincide con la cédula'), findsNWidgets(2), reason: 'documento y nombre');
      expect(find.text('Coincide con el recibo'), findsOneWidget);
      expect(find.text('Usar el de la foto'), findsNothing);
    });

    testWidgets('documento mal escrito: la foto propone el suyo, y usarlo dice «Corregido con la foto»',
        (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()),
          <String, String>{'documento': 'NUMERO 1.043.000.001\nGOMEZ LAURA'}));
      await t.pumpAndSettle();
      expect(find.text('La cédula dice 1043000001'), findsOneWidget);
      await t.tap(find.text('Usar el de la foto'));
      await t.pumpAndSettle();
      expect(t.widget<TextField>(find.widgetWithText(TextField, 'Documento')).controller!.text,
          '1043000001');
      expect(find.text('Corregido con la foto de la cédula'), findsOneWidget);
      expect(find.textContaining('no es el documento de la solicitud'), findsNothing,
          reason: 'no empuja a «otra persona» cuando lo corrigió la foto');
      expect(find.text('La cédula dice 1043000001'), findsNothing);
    });

    testWidgets('«Dejar el mío» lo esconde, y cambiar el valor lo vuelve a evaluar',
        (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()),
          <String, String>{'documento': 'NUMERO 1.043.000.001\nGOMEZ LAURA'}));
      await t.pumpAndSettle();
      await t.tap(find.text('Dejar el mío'));
      await t.pumpAndSettle();
      expect(find.text('La cédula dice 1043000001'), findsNothing);
      await t.enterText(find.widgetWithText(TextField, 'Documento'), '1043000011');
      await t.pumpAndSettle();
      expect(find.text('La cédula dice 1043000001'), findsOneWidget);
    });

    testWidgets('nombre con una palabra que no está: se nombra, sin «Usar»', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()),
          <String, String>{'documento': 'NUMERO 1.043.000.000\nAPELLIDOS GOMEZ\nNOMBRES'}));
      await t.pumpAndSettle();
      expect(find.text('En la cédula no aparece «LAURA»: revísalo'), findsOneWidget);
      expect(find.text('Usar el de la foto'), findsNothing);
    });

    testWidgets('dirección que no es la del recibo', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()),
          <String, String>{'direccion': 'FACTURA DE SERVICIO\nCALLE 80 # 12-40 BARRIO NORTE'}));
      await t.pumpAndSettle();
      expect(find.text('La dirección no coincide con la del recibo: revísala'), findsOneWidget);
      expect(find.text('Usar la del recibo'), findsNothing, reason: 'sin rótulo no se sabe cuál es');
    });

    //  El usuario (04/12/2026): «en todos los recibos dice dirección y sigue
    //  la dirección». Con el rótulo, el recibo propone la suya.
    testWidgets('el recibo dice cuál es su dirección: la propone, y usarla no se confirma sola',
        (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()), <String, String>{
        'direccion': 'DATOS DEL CONTRATO\nNombre: PEDRO PEREZ\nDirección: KR 1B CL 2 - 3 APTO 4\nLocalidad: CIUDAD',
      }));
      await t.pumpAndSettle();
      expect(find.text('El recibo dice: KR 1B CL 2 - 3 APTO 4'), findsOneWidget);
      await t.tap(find.text('Usar la del recibo'));
      await t.pumpAndSettle();
      expect(t.widget<TextField>(find.widgetWithText(TextField, 'Dirección')).controller!.text,
          'KR 1B CL 2 - 3 APTO 4');
      expect(find.text('Coincide con el recibo'), findsNothing, reason: 'se copió de la misma foto');
      expect(find.text('Tomada del recibo: revísala'), findsOneWidget);
    });

    testWidgets('pasaporte: el documento no se coteja', (WidgetTester t) async {
      _telefonoAlto(t);
      final Map<String, dynamic> l = _conPlanes();
      (l['borrador'] as Map<String, dynamic>)['tipo_documento'] = 'Pasaporte';
      await t.pumpWidget(montarConFotos(
          _ApiFalsa(lectura: l), <String, String>{'documento': 'NUMERO 1.043.000.001'}));
      await t.pumpAndSettle();
      expect(find.textContaining('La cédula dice'), findsNothing);
    });

    testWidgets('a nombre de otra persona: coteja lo que se escribe para ella', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conOtroTitular()),
          <String, String>{'documento': 'NUMERO 72.111.222\nPEREZ DIAZ\nCARLOS'}));
      await t.pumpAndSettle();
      await t.tap(find.text('A nombre de otra persona'));
      await t.pumpAndSettle();
      await t.enterText(find.widgetWithText(TextField, 'Nombre'), 'Carlos');
      await t.enterText(find.widgetWithText(TextField, 'Apellido'), 'Pérez Díaz');
      await t.enterText(find.widgetWithText(TextField, 'Documento'), '72111223');
      await t.pumpAndSettle();
      expect(find.text('La cédula dice 72111222'), findsOneWidget);
      expect(find.text('Coincide con la cédula'), findsOneWidget, reason: 'el nombre sí coincide');
    });

    testWidgets('sin foto en el teléfono no se dice nada', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()), <String, String>{}));
      await t.pumpAndSettle();
      expect(find.textContaining('Coincide con'), findsNothing);
      expect(find.textContaining('No se pudo leer la foto'), findsNothing);
      expect(find.textContaining('La cédula dice'), findsNothing);
    });

    testWidgets('una foto que no se pudo leer lo dice en gris, y nada se frena', (WidgetTester t) async {
      _telefonoAlto(t);
      await t.pumpWidget(montarConFotos(_ApiFalsa(lectura: _conPlanes()),
          <String, String>{'direccion': 'BORROSA'}));
      await t.pumpAndSettle();
      expect(find.text('No se pudo leer la foto: revísalo a mano'), findsOneWidget);
      final bool conAviso = _boton(t).onPressed == null;
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(_montar(_ApiFalsa(lectura: _conPlanes())));
      await t.pumpAndSettle();
      expect(_boton(t).onPressed == null, conAviso, reason: 'el aviso no cambia si se puede confirmar');
    });
  });
}

/// El servidor de hoy (26/11/2026): dice qué tipos de documento y qué
/// autorizaciones se le piden a otra persona.
Map<String, dynamic> _conOtroTitular() => <String, dynamic>{
      ..._borrador(),
      'otro_titular': <String, dynamic>{
        'tipos_de_documento': <String>['Cédula de ciudadanía', 'Cédula de extranjería', 'Pasaporte', 'NIT'],
        'autorizaciones': <Map<String, dynamic>>[
          <String, dynamic>{'id': 'habeas_data', 'obligatoria': true,
            'texto': 'Autoriza a LA EMPRESA el tratamiento de sus datos personales (habeas data, Ley 1581 de 2012).'},
          <String, dynamic>{'id': 'centrales_de_riesgo', 'obligatoria': false,
            'texto': 'Autoriza a LA EMPRESA a consultar y reportar su información en centrales de riesgo (Ley 1266 de 2008).'},
        ],
      },
    };

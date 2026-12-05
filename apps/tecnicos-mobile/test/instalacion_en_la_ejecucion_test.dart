/// LA INSTALACIÓN EN LA PANTALLA DE TRABAJO (26/11/2026).
///
/// Lo que pidió el usuario al probar una instalación en el teléfono:
///   * «quitar el letrero de cierre de trabajo y un botón para ver el
///     contrato donde está»;
///   * «la pantalla de reportar no debería salir en instalación, o por lo
///     menos mejor abajo».
/// Y el control: en un trabajo que NO es instalación, todo sigue como estaba.
library;

import 'package:campo/core/sync/sync_queue_service.dart';
import 'package:campo/core/theme/app_theme.dart';
import 'package:campo/features/censo_de_caja/censo_de_caja.dart';
import 'package:campo/features/ejecucion/datos_de_ejecucion.dart';
import 'package:campo/features/ejecucion/ejecucion_screen.dart';
import 'package:campo/features/contrato/contrato_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoyo/fuente_de_ejecucion_falsa.dart';

void _pantallaAlta(WidgetTester t) {
  t.view.physicalSize = const Size(1000, 4200);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
}

Widget _app(FuenteDeEjecucionFalsa fuente,
        {ApiDelContrato api = const _SinContrato(), ApiDelCenso censo = const ApiDelCenso()}) =>
    MaterialApp(
      theme: AppTheme.lightTheme,
      home: EjecucionScreen(
        ordenId: 'ot-1',
        fuente: fuente,
        apiDelContrato: api,
        apiDelCenso: censo,
        resumenDeSync: const SyncSummary(
          status: SyncStatus.idle,
          isSyncing: false,
          hasConnectionError: false,
          mutacionesPendientes: 0,
          mutacionesConflicto: 0,
          evidenciasPendientes: 0,
          datosDirty: 0,
        ),
      ),
    );

/// El contrato, como lo contesta el servidor.
class _ContratoFalso extends ApiDelContrato {
  const _ContratoFalso(this.cuerpo, {this.error});
  final Map<String, dynamic>? cuerpo;
  final String? error;
  @override
  Future<RespuestaDelServidor> leer(String ordenId) async =>
      RespuestaDelServidor(cuerpo: cuerpo, error: error);
}

class _SinContrato extends _ContratoFalso {
  const _SinContrato() : super(const <String, dynamic>{'contrato': null});
}

/// Un censo ya consultado, con un puerto libre para usar.
class _CensoConUnLibre extends ApiDelCenso {
  const _CensoConUnLibre();
  static const Map<String, dynamic> _censo = <String, dynamic>{
    'id': 'c1', 'caja': 'CTO 2', 'estado': 'listo', 'estado_etiqueta': 'Listo',
    'precintos': <Map<String, dynamic>>[
      <String, dynamic>{'id': 'l1', 'precinto': '9429', 'veredicto': 'libre',
        'veredicto_etiqueta': 'Libre', 'motivo': 'Es de un cliente cancelado.', 'usada': false},
    ],
  };
  @override
  Future<Map<String, dynamic>> leer(String ordenId) async =>
      <String, dynamic>{'disponible': true, 'censo': _censo};
  @override
  Future<Map<String, dynamic>> usar(String ordenId, String lineaId) async =>
      <String, dynamic>{'precinto': <String, dynamic>{'id': lineaId, 'usada': true}};
}

Map<String, dynamic> _seguimiento() => <String, dynamic>{
      'eventos': <dynamic>[],
      'momentos_registrados': <String>[],
      'formularios': <String, dynamic>{
        for (final String m in <String>['inicio', 'avance', 'bloqueo', 'cierre'])
          m: <String, dynamic>{
            'momento': m,
            'campos': <Map<String, dynamic>>[
              <String, dynamic>{
                'id': 'nota_$m',
                'titulo': 'Nota',
                'tipo': 'texto',
                'reglas': <String, dynamic>{'required': true},
              },
            ],
            'evidencias': <dynamic>[],
          },
      },
    };

FuenteDeEjecucionFalsa _fuente(String tipoCodigo) =>
    FuenteDeEjecucionFalsa(tipoCodigo: tipoCodigo)..seguimientoDado = _seguimiento();

Map<String, dynamic> _campo(String id, String paso) => <String, dynamic>{
      'id': id, 'titulo': 'Dato $id', 'tipo': 'texto', 'paso': paso,
      'reglas': <String, dynamic>{'required': false},
    };

/// Una instalación cuya plantilla dice en qué paso va cada botón (26/11/2026).
FuenteDeEjecucionFalsa _conBotonesPorPaso() => FuenteDeEjecucionFalsa(
      tipoCodigo: 'ftth_instalacion',
      requisitos: const <Map<String, dynamic>>[],
      campos: <Map<String, dynamic>>[
        _campo('a', 'paso_1'), _campo('b', 'paso_2'), _campo('c', 'paso_3'),
      ],
      pasos: const <Map<String, dynamic>>[
        <String, dynamic>{'id': 'paso_1', 'titulo': 'Puerto y acceso', 'botones': <String>['reportar']},
        <String, dynamic>{'id': 'paso_2', 'titulo': 'Contrato y documentos', 'botones': <String>['contrato']},
        <String, dynamic>{'id': 'paso_3', 'titulo': 'Instalación', 'botones': <String>['ip']},
      ],
    )..seguimientoDado = _seguimiento();

double _alto(WidgetTester t, Finder f) => t.getTopLeft(f.first).dy;

void main() {
  testWidgets('EN UNA INSTALACIÓN: «Ver el contrato» donde estaba «Cierre de trabajo»',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_fuente('ftth_instalacion')));
    await t.pumpAndSettle();

    expect(find.text('Cierre de trabajo'), findsNothing);
    expect(find.text('Ver el contrato'), findsOneWidget,
        reason: 'un solo botón: el de arriba se quitó');
    expect(find.textContaining('créalo aquí'), findsNothing);
  });

  testWidgets('EN UNA INSTALACIÓN: los reportes van al final, debajo del contrato',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_fuente('ftth_instalacion')));
    await t.pumpAndSettle();

    //  No se quitan: «no hay puerto» se reporta como bloqueo con el NOC.
    expect(find.text('Bloqueo'), findsOneWidget);
    expect(_alto(t, find.text('Bloqueo')), greaterThan(_alto(t, find.text('Ver el contrato'))));
    expect(_alto(t, find.text('Bloqueo')), greaterThan(_alto(t, find.text('Datos del trabajo'))),
        reason: 'debajo del formulario, no arriba');
  });

  testWidgets('EN UNA INSTALACIÓN, sin «Cierre de trabajo», lo que falta se sigue nombrando y '
      'Finalizar no cierra', (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _fuente('ftth_instalacion');
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();

    //  La franja fija de arriba nombra lo que falta: es el mismo veredicto
    //  que tenía el bloque que se quitó.
    expect(find.textContaining('Falta: '), findsOneWidget);
    await t.tap(find.text('Finalizar'));
    await t.pumpAndSettle();
    expect(f.transiciones, isEmpty, reason: 'con obligatorios vacíos no se cierra');
  });

  testWidgets('EL CONTROL: un trabajo que no es instalación queda como estaba',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_fuente('ftth_correctivo')));
    await t.pumpAndSettle();

    expect(find.text('Cierre de trabajo'), findsOneWidget);
    expect(find.text('Ver el contrato'), findsNothing);
    expect(find.text('Bloqueo'), findsOneWidget);
    expect(_alto(t, find.text('Bloqueo')), lessThan(_alto(t, find.text('Datos del trabajo'))),
        reason: 'en un correctivo los reportes siguen arriba');
  });

  testWidgets('BOTONES POR PASO: «Reportar» solo en su paso y «Ver el contrato» solo en el suyo',
      (WidgetTester t) async {
    //  El usuario: «en cada paso al último siempre sale ver contrato y
    //  reportar». Eligió el contrato en el paso 2 y reportar en el paso 1.
    _pantallaAlta(t);
    await t.pumpWidget(_app(_conBotonesPorPaso()));
    await t.pumpAndSettle();

    expect(find.text('1. Puerto y acceso'), findsOneWidget);
    expect(find.text('Bloqueo'), findsOneWidget);
    expect(find.text('Ver el contrato'), findsNothing);

    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.text('Ver el contrato'), findsOneWidget);
    expect(find.text('Bloqueo'), findsNothing);

    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 3(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.text('Ver el contrato'), findsNothing, reason: 'un paso sin botones no los muestra');
    expect(find.text('Bloqueo'), findsNothing);
    expect(find.text('Cierre de trabajo'), findsNothing);
  });

  //  EL TITULAR DEL CONTRATO, ANTES DE LA CÉDULA (04/12/2026). El usuario:
  //  «poner el botón de a nombre de otra persona afuera, antes de poner la
  //  cédula».
  testWidgets('en el paso del contrato se elige el titular, se recuerda y el contrato abre así',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _conBotonesPorPaso();
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    expect(find.text('Titular del contrato'), findsNothing, reason: 'solo en el paso del contrato');

    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.text('Titular del contrato'), findsOneWidget);
    expect(_alto(t, find.text('Titular del contrato')), lessThan(_alto(t, find.text('Ver el contrato'))));
    await t.tap(find.text('Otra persona'));
    await t.pumpAndSettle();
    expect(f.titularOtraPersona['ot-1'], isTrue, reason: 'se recuerda por orden');

    await t.tap(find.text('Ver el contrato'));
    await t.pumpAndSettle();
    expect(t.widget<ContratoScreen>(find.byType(ContratoScreen)).empezarConOtraPersona, isTrue);
  });

  //  REVISIÓN FINAL (04/12/2026): «antes de poner la cédula» es antes de la
  //  FOTO de la cédula, esté en el paso que esté, no en el paso del botón.
  FuenteDeEjecucionFalsa conCedulaEnElPaso1({bool yaTomada = false}) => FuenteDeEjecucionFalsa(
        tipoCodigo: 'ftth_instalacion',
        requisitos: const <Map<String, dynamic>>[
          <String, dynamic>{'id': 'foto_cedula', 'titulo': 'Foto de la cédula', 'tipo': 'foto',
            'paso': 'paso_1', 'cotejar': 'documento'},
        ],
        evidencias: <Map<String, dynamic>>[
          if (yaTomada) FuenteDeEjecucionFalsa.evidencia(requisitoId: 'foto_cedula'),
        ],
        campos: <Map<String, dynamic>>[_campo('a', 'paso_1'), _campo('b', 'paso_2')],
        pasos: const <Map<String, dynamic>>[
          <String, dynamic>{'id': 'paso_1', 'titulo': 'Documentos', 'botones': <String>[]},
          <String, dynamic>{'id': 'paso_2', 'titulo': 'Contrato', 'botones': <String>['contrato']},
        ],
      )..seguimientoDado = _seguimiento();

  testWidgets('la tarjeta del titular va en el paso de la FOTO de la cédula, arriba de ella',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(conCedulaEnElPaso1()));
    await t.pumpAndSettle();
    expect(find.text('Titular del contrato'), findsOneWidget);
    expect(_alto(t, find.text('Titular del contrato')), lessThan(_alto(t, find.text('Foto de la cédula'))));

    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.text('Titular del contrato'), findsNothing, reason: 'una sola vez, donde está la foto');
  });

  testWidgets('elegir «Otra persona» con la foto de la cédula ya tomada avisa que se rehaga',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(conCedulaEnElPaso1(yaTomada: true)));
    await t.pumpAndSettle();
    expect(find.textContaining('tomala de nuevo'), findsNothing);
    await t.tap(find.text('Otra persona'));
    await t.pumpAndSettle();
    expect(find.textContaining('tomala de nuevo'), findsOneWidget);
  });

  //  EL USUARIO, EN CAMPO (04/12/2026): «donde dice quién pidió sale el nombre
  //  de Mario, y Mario es el cliente con que se crean los tickets de prueba».
  //  La orden de una instalación se abre sobre un cliente DE PASO: quien pidió
  //  el servicio es el de la solicitud, el mismo que lee el contrato.
  testWidgets('«Quien pidió el servicio» nombra al de la solicitud, nunca al cliente de la orden',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_conBotonesPorPaso(), api: const _ContratoFalso(<String, dynamic>{
      'contrato': null,
      'borrador': <String, dynamic>{
        'cliente': <String, dynamic>{'nombre': 'Laura', 'apellido': 'Gómez'},
      },
    })));
    await t.pumpAndSettle();
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    final Finder opcion = find.ancestor(of: find.text('Quien pidió el servicio'), matching: find.byType(Row)).first;
    expect(find.descendant(of: opcion, matching: find.text('Laura Gómez')), findsOneWidget);
    expect(find.descendant(of: opcion, matching: find.text('Carlos Gómez Rincón')), findsNothing,
        reason: 'el nombre de la orden es el del cliente de paso');
  });

  testWidgets('sin el contrato del servidor (sin señal), «Quien pidió» va sin nombre', (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_conBotonesPorPaso()));
    await t.pumpAndSettle();
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    final Finder opcion = find.ancestor(of: find.text('Quien pidió el servicio'), matching: find.byType(Row)).first;
    expect(find.descendant(of: opcion, matching: find.text('Carlos Gómez Rincón')), findsNothing);
  });

  testWidgets('el titular elegido antes se lee al abrir la orden', (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _conBotonesPorPaso()..titularOtraPersona['ot-1'] = true;
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    await t.tap(find.text('Ver el contrato'));
    await t.pumpAndSettle();
    expect(t.widget<ContratoScreen>(find.byType(ContratoScreen)).empezarConOtraPersona, isTrue);
  });

  testWidgets('«MOSTRAR SOLO SI…»: el botón sale recién al tocar «No», y se va al tocar «Sí»',
      (WidgetTester t) async {
    //  El usuario, probando el censo (02/12/2026): «debería salir apenas se
    //  presiona no en hay puerto disponible en la caja». Se prueba con
    //  «Reportar» porque pasa por la MISMA decisión (`sale`) que el censo y
    //  no pide servidor.
    _pantallaAlta(t);
    await t.pumpWidget(_app(FuenteDeEjecucionFalsa(
      tipoCodigo: 'ftth_instalacion',
      requisitos: const <Map<String, dynamic>>[],
      campos: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'puerto', 'titulo': '¿Hay puerto disponible?', 'tipo': 'seleccion',
          'paso': 'paso_1',
          'reglas': <String, dynamic>{'required': false, 'options': <String>['Sí', 'No']},
        },
        _campo('b', 'paso_2'),
      ],
      pasos: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'paso_1', 'titulo': 'Puerto y acceso', 'botones': <String>['reportar'],
          'botones_si': <String, dynamic>{
            'reportar': <String, dynamic>{'campo': 'puerto', 'valor': 'No'},
          },
        },
        <String, dynamic>{'id': 'paso_2', 'titulo': 'Contrato', 'botones': <String>['contrato']},
      ],
    )..seguimientoDado = _seguimiento()));
    await t.pumpAndSettle();

    expect(find.text('Bloqueo'), findsNothing, reason: 'sin respuesta todavía, no sale');

    await t.tap(find.byKey(const Key('opcion-puerto-No')));
    await t.pumpAndSettle();
    expect(find.text('Bloqueo'), findsOneWidget, reason: 'apenas toca «No»');

    await t.tap(find.byKey(const Key('opcion-puerto-Sí')));
    await t.pumpAndSettle();
    expect(find.text('Bloqueo'), findsNothing, reason: 'cambió a «Sí»: se va');
  });

  testWidgets('«USAR ESTE PUERTO» en el censo contesta «¿Hay puerto?» = «Sí»',
      (WidgetTester t) async {
    //  El usuario (03/12/2026): «al momento de presionar usar puerto debería
    //  cambiar automático el hay puerto no a sí».
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = FuenteDeEjecucionFalsa(
      tipoCodigo: 'ftth_instalacion',
      requisitos: const <Map<String, dynamic>>[],
      campos: <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'puerto', 'titulo': '¿Hay puerto disponible?', 'tipo': 'seleccion',
          'paso': 'paso_1',
          'reglas': <String, dynamic>{'required': false, 'options': <String>['Sí', 'No']},
        },
        _campo('b', 'paso_2'),
      ],
      pasos: const <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'paso_1', 'titulo': 'Puerto y acceso', 'botones': <String>['censo'],
          'botones_si': <String, dynamic>{
            'censo': <String, dynamic>{'campo': 'puerto', 'valor': 'No'},
          },
        },
        <String, dynamic>{'id': 'paso_2', 'titulo': 'Contrato', 'botones': <String>['contrato']},
      ],
    )..seguimientoDado = _seguimiento();
    await t.pumpWidget(_app(f, censo: const _CensoConUnLibre()));
    await t.pumpAndSettle();

    await t.tap(find.byKey(const Key('opcion-puerto-No')));
    await t.pumpAndSettle();
    await t.tap(find.text('Ver el censo'));
    await t.pumpAndSettle();
    await t.tap(find.text('Usar este puerto'));
    await t.pumpAndSettle();
    expect(f.guardados.last, <String, dynamic>{'clave': 'puerto', 'valor': 'Sí'});

    await t.pageBack();
    await t.pumpAndSettle();
    expect(find.text('¿La caja está llena?'), findsNothing,
        reason: 'con «Sí», el censo ya no hace falta en el paso');
  });

  test('una condición que no se entiende ESCONDE el botón, nunca lo deja siempre a la vista', () {
    final Map<String, CondicionDeBoton> c = CondicionDeBoton.leer(<String, dynamic>{
      'censo': 'No',
      'onu': <String, dynamic>{'campo': '', 'valor': 'No'},
    });
    final PasoDeEjecucion p = PasoDeEjecucion(
        id: 'p', titulo: 'P', campos: const <dynamic>[], evidencias: const <dynamic>[],
        botones: const <String>['censo', 'onu', 'ip'], botonesSi: c);
    final Map<String, dynamic> valores = <String, dynamic>{'': 'No', 'x': 'No'};
    expect(p.muestra('censo', valores), isFalse);
    expect(p.muestra('onu', valores), isFalse);
    expect(p.muestra('ip', valores), isTrue, reason: 'sin condición sale siempre');
    expect(p.muestra('contrato', valores), isFalse, reason: 'no está en el paso');
    expect(
        const CondicionDeBoton(campo: 'x', valor: 'No').seCumple(<String, dynamic>{'x': ' no '}),
        isTrue);
  });

  test('«USAR ESTE PUERTO» contesta la OTRA opción, y solo si hay exactamente dos', () {
    PasoDeEjecucion paso(String valor) => PasoDeEjecucion(
        id: 'p', titulo: 'P', campos: const <dynamic>[], evidencias: const <dynamic>[],
        botones: const <String>['censo'],
        botonesSi: <String, CondicionDeBoton>{'censo': CondicionDeBoton(campo: 'puerto', valor: valor)});
    Map<String, dynamic> campo(List<String> opciones) => <String, dynamic>{
          'id': 'puerto', 'tipo': 'seleccion', 'reglas': <String, dynamic>{'options': opciones}};

    expect(respuestaAlConseguirPuerto(paso('No'), <dynamic>[campo(<String>['Sí', 'No'])]),
        ('puerto', 'Sí'));
    expect(respuestaAlConseguirPuerto(paso(' no '), <dynamic>[campo(<String>['No', 'Si'])]),
        ('puerto', 'Si'), reason: 'la opción se escribe como en la plantilla');
    expect(respuestaAlConseguirPuerto(paso('No'), <dynamic>[campo(<String>['Sí', 'No', 'Tal vez'])]),
        isNull, reason: 'con tres opciones no hay una «otra» sin adivinar');
    expect(respuestaAlConseguirPuerto(paso('No'), const <dynamic>[]), isNull);
    final PasoDeEjecucion sinCondicion = PasoDeEjecucion(
        id: 'p', titulo: 'P', campos: const <dynamic>[], evidencias: const <dynamic>[],
        botones: const <String>['censo']);
    expect(respuestaAlConseguirPuerto(sinCondicion, <dynamic>[campo(<String>['Sí', 'No'])]), isNull);
  });

  testWidgets('EN UNA INSTALACIÓN NO SALE «INICIO»; en un correctivo sí (el control)',
      (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_fuente('ftth_instalacion')));
    await t.pumpAndSettle();
    expect(find.text('Avance'), findsOneWidget);
    expect(find.text('Inicio'), findsNothing);

    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(_app(_fuente('ftth_correctivo')));
    await t.pumpAndSettle();
    expect(find.text('Inicio'), findsOneWidget);
  });

  testWidgets('LA IP QUE ASIGNÓ EL SISTEMA sale en su paso, se copia y no se edita',
      (WidgetTester t) async {
    //  El usuario: «en el paso 4 debe salir la IP que asignó el sistema, y que
    //  deje copiar pero no modificar».
    _pantallaAlta(t);
    String? copiado;
    t.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform,
        (MethodCall llamada) async {
      if (llamada.method == 'Clipboard.setData') {
        copiado = (llamada.arguments as Map<dynamic, dynamic>)['text'] as String?;
      }
      return null;
    });
    addTearDown(() => t.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));
    await t.pumpWidget(_app(_conBotonesPorPaso(),
        api: const _ContratoFalso(<String, dynamic>{
          'contrato': <String, dynamic>{'numero': 'C-1', 'ip_elegida': '172.16.30.13'},
        })));
    await t.pumpAndSettle();
    expect(find.text('172.16.30.13'), findsNothing, reason: 'en el paso 1 no va');

    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 3(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.text('172.16.30.13'), findsOneWidget);
    expect(find.widgetWithText(TextField, '172.16.30.13'), findsNothing, reason: 'no es un campo');
    await t.tap(find.bySemanticsLabel('Copiar la IP'));
    await t.pumpAndSettle();
    expect(copiado, '172.16.30.13');
    expect(find.text('IP 172.16.30.13 copiada'), findsOneWidget);
  });

  testWidgets('sin contrato todavía, o sin señal, lo dice', (WidgetTester t) async {
    _pantallaAlta(t);
    await t.pumpWidget(_app(_conBotonesPorPaso()));
    await t.pumpAndSettle();
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 3(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.textContaining('la IP se asigna al crearlo'), findsOneWidget);

    await t.pumpWidget(const SizedBox());
    await t.pumpWidget(_app(_conBotonesPorPaso(),
        api: const _ContratoFalso(null, error: 'sin señal')));
    await t.pumpAndSettle();
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 3(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.textContaining('Sin señal'), findsOneWidget);
  });


  // ------------------------------------------------------------------------
  //  ENVIAR A VALIDACIÓN (27/11/2026). El usuario: «el técnico termina y debe
  //  haber un botón de mandar a validar, y si confirman que está bien finaliza
  //  el trabajo». Lo decide el servidor, no el código de la plantilla: en
  //  producción la de instalaciones es `traslado_servicio` (OT-501).
  // ------------------------------------------------------------------------
  FuenteDeEjecucionFalsa sinNadaQueFalte({required int? valida, String tipo = 'traslado_servicio'}) =>
      FuenteDeEjecucionFalsa(
        tipoCodigo: tipo,
        labor: 'instalacion',
        validaUnaPersona: valida,
        campos: <Map<String, dynamic>>[_campo('a', 'paso_1')],
        requisitos: const <Map<String, dynamic>>[],
        materiales: <Map<String, dynamic>>[FuenteDeEjecucionFalsa.material()],
      );

  testWidgets('LA REVISA UNA PERSONA: «Enviar a validación», y al enviarla dice qué sigue',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = sinNadaQueFalte(valida: 1);
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();

    expect(find.text('Finalizar'), findsNothing);
    await t.tap(find.text('Enviar a validación'));
    await t.pumpAndSettle();
    expect(find.text('Antes de enviar a validación, revisá'), findsOneWidget);
    await t.tap(find.text('Está bien, enviar'));
    await t.pumpAndSettle();

    expect(f.transiciones, hasLength(1));
    expect(f.transiciones.first['estado'], 'completada_pendiente_sync',
        reason: 'enviar a validación es la misma transición: la decide el servidor');
    expect(find.text('Enviada a validación'), findsOneWidget);
    expect(find.textContaining('«Finalizar trabajo»'), findsOneWidget);
    //  27/11/2026: el material y el cierre van DESPUÉS de aprobar.
    expect(f.reportes.where((Map<String, dynamic> r) => r['momento'] == 'cierre'), isEmpty,
        reason: 'enviar a validación no manda el reporte de cierre');
  });

  testWidgets('ENVIAR A VALIDACIÓN NO PREGUNTA POR EL MATERIAL aunque no haya ninguno',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = FuenteDeEjecucionFalsa(
      tipoCodigo: 'traslado_servicio', labor: 'instalacion', validaUnaPersona: 1,
      campos: <Map<String, dynamic>>[_campo('a', 'paso_1')],
      requisitos: const <Map<String, dynamic>>[],
    );
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await t.tap(find.text('Enviar a validación'));
    await t.pumpAndSettle();
    await t.tap(find.text('Está bien, enviar'));
    await t.pumpAndSettle();
    expect(find.textContaining('No hay materiales registrados'), findsNothing);
    expect(f.transiciones, hasLength(1));
  });

  testWidgets('MATERIAL Y CIERRE (después de aprobar): guarda el cierre y NO cambia el estado',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = sinNadaQueFalte(valida: 1)..seguimientoDado = _seguimiento();
    await t.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: EjecucionScreen(
        ordenId: 'ot-1', fuente: f, apiDelContrato: const _SinContrato(),
        soloMaterialYCierre: true,
        resumenDeSync: const SyncSummary(
          status: SyncStatus.idle, isSyncing: false, hasConnectionError: false,
          mutacionesPendientes: 0, mutacionesConflicto: 0, evidenciasPendientes: 0, datosDirty: 0),
      ),
    ));
    await t.pumpAndSettle();

    expect(find.textContaining('Material y cierre · OT #'), findsOneWidget);
    expect(find.text('Material utilizado'), findsOneWidget);
    expect(find.text('Dato a'), findsNothing, reason: 'los datos ya aprobados no se muestran');
    await t.tap(find.text('Guardar material y cierre'));
    await t.pumpAndSettle();
    expect(find.text('Antes de finalizar, revisá'), findsOneWidget);
    await t.tap(find.text('Está bien, guardar'));
    await t.pumpAndSettle();

    expect(f.transiciones, isEmpty, reason: 'la orden la cierra «Finalizar trabajo», no esto');
    expect(f.reportes.where((Map<String, dynamic> r) => r['momento'] == 'cierre'), hasLength(1));
    expect(find.text('Material y cierre guardados'), findsOneWidget);
  });

  testWidgets('EL CONTROL: si el servidor dice que no la revisa nadie, sigue «Finalizar»',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = sinNadaQueFalte(valida: 0, tipo: 'ftth_instalacion');
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();

    expect(find.text('Enviar a validación'), findsNothing);
    await t.tap(find.text('Finalizar'));
    await t.pumpAndSettle();
    await t.tap(find.text('Está bien, finalizar'));
    await t.pumpAndSettle();
    expect(f.transiciones, hasLength(1));
    expect(find.text('Trabajo terminado en campo'), findsOneWidget);
  });

  testWidgets('A 360 PX, con la letra del teléfono y al 130 %, «Enviar a validación» entra entero',
      (WidgetTester t) async {
    //  Con la letra de las pruebas (cada letra es un cuadrado) nada entra: se
    //  mide con Inter, la que dibuja el teléfono. Y al 130 %, que es lo
    //  primero que sube quien trabaja al sol.
    final FontLoader inter = FontLoader(AppTypography.familiaTexto)
      ..addFont(rootBundle.load('assets/fonts/Inter-SemiBold.ttf'));
    await inter.load();
    t.view.physicalSize = const Size(360, 800);
    t.view.devicePixelRatio = 1.0;
    t.platformDispatcher.textScaleFactorTestValue = 1.3;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    addTearDown(t.platformDispatcher.clearTextScaleFactorTestValue);
    await t.pumpWidget(_app(sinNadaQueFalte(valida: 1)));
    await t.pumpAndSettle();

    final Finder texto = find.text('Enviar a validación');
    expect(texto, findsOneWidget);
    final RenderParagraph p = t.renderObject<RenderParagraph>(texto);
    expect(p.didExceedMaxLines, isFalse, reason: 'el botón principal no se corta');
  });
}

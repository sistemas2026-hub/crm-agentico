/// LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACIÓN, EN LA PANTALLA (06/12/2026).
///
/// El usuario: «cómo se hace si el técnico se le olvidó activar la ONU». La
/// regla sola está en `onu_antes_de_enviar_test.dart`; acá se prueba lo que el
/// técnico ve y lo que la pantalla guarda: que no envía sin activarla, que le
/// ofrece ir a activarla o avisar que no pudo, y que con el aviso sí envía.
/// Y los controles: donde no se pide, todo sigue como estaba.
library;

import 'package:campo/core/sync/sync_queue_service.dart';
import 'package:campo/core/theme/app_theme.dart';
import 'package:campo/features/contrato/contrato_screen.dart';
import 'package:campo/features/ejecucion/ejecucion_screen.dart';
import 'package:campo/features/ejecucion/onu_antes_de_enviar.dart';
import 'package:campo/features/ejecucion/widgets/activar_onu.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'apoyo/fuente_de_ejecucion_falsa.dart';

void _pantallaAlta(WidgetTester t) {
  t.view.physicalSize = const Size(1000, 4200);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
}

class _SinContrato extends ApiDelContrato {
  const _SinContrato();
  @override
  Future<RespuestaDelServidor> leer(String ordenId) async =>
      const RespuestaDelServidor(cuerpo: <String, dynamic>{'contrato': null});
}

/// La ONU, como la contesta el servidor: el último pedido de la orden.
class _Onu extends ApiDeLaOnu {
  _Onu({this.ultima, this.yaEstabaEnLaRed = false});
  final Map<String, dynamic>? ultima;
  final bool yaEstabaEnLaRed;

  @override
  Future<Map<String, dynamic>> estado(String ordenId, {String? serial}) async => <String, dynamic>{
        'encendido': true,
        'ultima': ultima,
        'onu': serial == null
            ? null
            : <String, dynamic>{'estado': yaEstabaEnLaRed ? 'ya_estaba' : 'no_espera'},
      };
}

const SyncSummary _sync = SyncSummary(
  status: SyncStatus.idle, isSyncing: false, hasConnectionError: false,
  mutacionesPendientes: 0, mutacionesConflicto: 0, evidenciasPendientes: 0, datosDirty: 0);

Widget _app(FuenteDeEjecucionFalsa fuente, {ApiDeLaOnu? onu, bool soloMaterialYCierre = false}) =>
    MaterialApp(
      theme: AppTheme.lightTheme,
      home: EjecucionScreen(
        ordenId: 'ot-1',
        fuente: fuente,
        apiDelContrato: const _SinContrato(),
        apiDeLaOnu: onu ?? _Onu(),
        soloMaterialYCierre: soloMaterialYCierre,
        resumenDeSync: _sync,
      ),
    );

Map<String, dynamic> _campo(String id, String paso, {bool obligatorio = false}) => <String, dynamic>{
      'id': id, 'titulo': 'Dato $id', 'tipo': 'texto', 'paso': paso,
      'reglas': <String, dynamic>{'required': obligatorio},
      //  El serial se lee con la cámara: con lo escrito ahí busca el recuadro.
      if (id == 'serial') 'escaneable': true,
    };

/// Una instalación a la que no le falta nada, con «Activar la ONU» en el paso
/// 2 de 3 —como en la plantilla real: la ONU no va en el último paso—.
FuenteDeEjecucionFalsa _instalacion({
  int? pide = 1,
  int? activada = 0,
  int valida = 1,
  Map<String, dynamic>? valores,
  List<Map<String, dynamic>>? campos,
  List<String> botonesDelPaso2 = const <String>['onu'],
}) =>
    FuenteDeEjecucionFalsa(
      tipoCodigo: 'traslado_servicio',
      labor: 'instalacion',
      validaUnaPersona: valida,
      pideActivarOnu: pide,
      onuActivada: activada,
      valores: valores,
      campos: campos ??
          <Map<String, dynamic>>[
            _campo('a', 'paso_1'), _campo('serial', 'paso_2'), _campo('c', 'paso_3'),
          ],
      requisitos: const <Map<String, dynamic>>[],
      materiales: <Map<String, dynamic>>[FuenteDeEjecucionFalsa.material()],
      pasos: <Map<String, dynamic>>[
        const <String, dynamic>{'id': 'paso_1', 'titulo': 'Puerto y acceso', 'botones': <String>['reportar']},
        <String, dynamic>{'id': 'paso_2', 'titulo': 'Instalación', 'botones': botonesDelPaso2},
        const <String, dynamic>{'id': 'paso_3', 'titulo': 'Cierre'},
      ],
    );

Future<void> _irAlUltimoPaso(WidgetTester t) async {
  await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 3(, completo)?$')));
  await t.pumpAndSettle();
}

Future<void> _enviar(WidgetTester t, {String boton = 'Enviar a validación'}) async {
  await t.tap(find.text(boton));
  await t.pumpAndSettle();
}

Map<String, dynamic>? _avisoGuardado(FuenteDeEjecucionFalsa f) {
  final Iterable<Map<String, dynamic>> filas =
      f.guardados.where((Map<String, dynamic> g) => g['clave'] == claveOnuNoActivada);
  return filas.isEmpty ? null : filas.last;
}

void main() {
  testWidgets('SIN ACTIVAR LA ONU NO ENVÍA: dice que falta y ofrece las dos salidas',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    expect(find.textContaining('Falta: Activar la ONU'), findsOneWidget,
        reason: 'arriba y fijo, antes de intentar enviar');
    await _irAlUltimoPaso(t);

    await _enviar(t);
    expect(find.text('Falta activar la ONU'), findsOneWidget);
    expect(find.textContaining('activa la ONU en el paso «Instalación»'), findsOneWidget);
    expect(find.text('Ir a activarla'), findsOneWidget);
    expect(find.text('Antes de enviar a validación, revisá'), findsNothing);
    expect(f.transiciones, isEmpty, reason: 'la orden no salió del teléfono');
    expect(_avisoGuardado(f), isNull, reason: 'frenar no es avisar: nada se guardó solo');
  });

  testWidgets('«IR A ACTIVARLA» lleva al paso de la ONU, que no es el último',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await _irAlUltimoPaso(t);
    expect(find.text('Buscar la ONU en la red'), findsNothing, reason: 'en el paso 3 no está el recuadro');

    await _enviar(t);
    await t.tap(find.text('Ir a activarla'));
    await t.pumpAndSettle();
    expect(find.text('Buscar la ONU en la red'), findsOneWidget);
    expect(find.text('No pude activarla'), findsOneWidget, reason: 'la salida también está en el recuadro');
    expect(f.transiciones, isEmpty);
  });

  testWidgets('«NO PUDE ACTIVARLA»: elige el motivo, queda guardado en la orden y AHÍ SÍ envía',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await _irAlUltimoPaso(t);
    await _enviar(t);
    await t.tap(find.text('No pude activarla'));
    await t.pumpAndSettle();

    expect(find.text('¿Por qué no pudiste activar la ONU?'), findsOneWidget);
    FilledButton avisar() => t.widget<FilledButton>(find.byKey(const ValueKey<String>('avisar-onu')));
    expect(avisar().onPressed, isNull, reason: 'sin motivo no se avisa');
    await t.tap(find.text('No hay señal en el sitio'));
    await t.pumpAndSettle();
    expect(avisar().onPressed, isNotNull);
    await t.tap(find.byKey(const ValueKey<String>('avisar-onu')));
    await t.pumpAndSettle();

    expect(_avisoGuardado(f)!['valor'], <String, dynamic>{'motivo': 'sin_senal', 'detalle': ''},
        reason: 'viaja como un dato más de la orden: se guarda sin señal y sube solo');
    expect(find.textContaining('Falta: Activar la ONU'), findsNothing);
    expect(f.transiciones, isEmpty, reason: 'avisar no envía sin que confirme el resumen');

    //  Sigue solo con el envío que el técnico había pedido: el resumen.
    expect(find.text('Antes de enviar a validación, revisá'), findsOneWidget);
    expect(
        find.text('Activar la ONU: Sin activar. Avisaste a la oficina: No hay señal en el sitio'),
        findsOneWidget,
        reason: 'el resumen lo dice antes de enviar');
    await t.tap(find.text('Está bien, enviar'));
    await t.pumpAndSettle();
    expect(f.transiciones, hasLength(1));
    expect(find.text('Enviada a validación'), findsOneWidget);
  });

  testWidgets('«OTRO MOTIVO» exige decir qué pasó', (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await _irAlUltimoPaso(t);
    await _enviar(t);
    await t.tap(find.text('No pude activarla'));
    await t.pumpAndSettle();
    await t.tap(find.text('Otro motivo'));
    await t.pumpAndSettle();
    FilledButton avisar() => t.widget<FilledButton>(find.byKey(const ValueKey<String>('avisar-onu')));
    expect(avisar().onPressed, isNull);
    expect(find.text('Escribe qué pasó, para que la oficina lo entienda.'), findsOneWidget);

    await t.enterText(find.byKey(const ValueKey<String>('detalle-del-aviso-de-onu')),
        'El cliente no dejó entrar al cuarto');
    await t.pumpAndSettle();
    expect(avisar().onPressed, isNotNull);
    await t.tap(find.byKey(const ValueKey<String>('avisar-onu')));
    await t.pumpAndSettle();
    expect(_avisoGuardado(f)!['valor'],
        <String, dynamic>{'motivo': 'otro', 'detalle': 'El cliente no dejó entrar al cuarto'});
    expect(find.text('Activar la ONU: Sin activar. Avisaste a la oficina: El cliente no dejó entrar al cuarto'),
        findsOneWidget);
    await t.tap(find.text('Corregir'));
    await t.pumpAndSettle();
    expect(f.transiciones, isEmpty, reason: '«Corregir» en el resumen no envía');
  });

  testWidgets('CERRAR LA HOJA SIN AVISAR no guarda nada y sigue sin enviar', (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await _irAlUltimoPaso(t);
    await _enviar(t);
    await t.tap(find.text('No pude activarla'));
    await t.pumpAndSettle();
    await t.tapAt(const Offset(10, 10));
    await t.pumpAndSettle();
    expect(find.text('¿Por qué no pudiste activar la ONU?'), findsNothing);
    expect(_avisoGuardado(f), isNull);
    await _enviar(t);
    expect(find.text('Falta activar la ONU'), findsOneWidget);
    expect(f.transiciones, isEmpty);
  });

  testWidgets('ACTIVADA SEGÚN EL SERVIDOR: envía sin preguntar por la ONU', (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion(activada: 1);
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    expect(find.textContaining('Falta:'), findsNothing);
    await _irAlUltimoPaso(t);
    await _enviar(t);
    expect(find.text('Falta activar la ONU'), findsNothing);
    expect(find.text('Activar la ONU: Activada en la red'), findsOneWidget);
    await t.tap(find.text('Está bien, enviar'));
    await t.pumpAndSettle();
    expect(f.transiciones, hasLength(1));
  });

  testWidgets('EL RECUADRO LA VE ACTIVADA aunque la fila del teléfono diga que no: lo recuerda y envía',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    final _Onu onu = _Onu(ultima: <String, dynamic>{
      'estado': 'activada', 'en_vuelo': false, 'olt': '3', 'placa': '3', 'puerto': '6'});
    await t.pumpWidget(_app(f, onu: onu));
    await t.pumpAndSettle();
    await _irAlUltimoPaso(t);
    await _enviar(t);
    expect(find.text('Falta activar la ONU'), findsOneWidget,
        reason: 'el teléfono todavía no lo sabe: la fila se refresca al sincronizar');
    await t.tap(find.text('Ir a activarla'));
    await t.pumpAndSettle();

    expect(find.text('ONU activada en la red (OLT 3 · placa 3 · puerto 6).'), findsOneWidget);
    expect(f.onusMarcadas, <String>['ot-1'], reason: 'el teléfono lo recuerda para la próxima vez');
    expect(find.textContaining('Falta: Activar la ONU'), findsNothing);
    await _irAlUltimoPaso(t);
    await _enviar(t);
    expect(find.text('Antes de enviar a validación, revisá'), findsOneWidget);
    expect(_avisoGuardado(f), isNull, reason: 'activada: no hay nada que avisar');
  });

  testWidgets('LA BÚSQUEDA LA ENCUENTRA YA ACTIVADA EN LA RED: se avisa sola con el serial y deja enviar',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f =
        _instalacion(valores: <String, dynamic>{'serial': 'FHTT12345678'});
    await t.pumpWidget(_app(f, onu: _Onu(yaEstabaEnLaRed: true)));
    await t.pumpAndSettle();
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    await t.tap(find.text('Buscar la ONU en la red'));
    await t.pumpAndSettle();

    expect(find.text('Esta ONU ya está activada en la red.'), findsOneWidget);
    expect(_avisoGuardado(f)!['valor'],
        <String, dynamic>{'motivo': 'ya_estaba', 'detalle': 'serial FHTT12345678'},
        reason: 'buscar solo lee: sin este aviso no habría nada que activar ni forma de enviar');
    expect(f.onusMarcadas, isEmpty, reason: 'no la activó esta orden: la oficina la revisa');
    await _irAlUltimoPaso(t);
    await _enviar(t);
    expect(find.text('Falta activar la ONU'), findsNothing);
    expect(find.text('Activar la ONU: Ya estaba activada en la red. La oficina la revisa.'),
        findsOneWidget);
  });

  testWidgets('YA AVISADA AL ABRIR (el aviso vino con la orden): envía, y el recuadro lo dice',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion(valores: <String, dynamic>{
      claveOnuNoActivada: <String, dynamic>{'motivo': 'no_aparece', 'detalle': 'probé 3 veces'},
    });
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    expect(find.textContaining('Falta:'), findsNothing);
    await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
    await t.pumpAndSettle();
    expect(find.textContaining('no pudiste activarla: La ONU no aparece en la red (probé 3 veces).'),
        findsOneWidget);

    //  Y si quita el aviso, vuelve a faltar.
    await t.tap(find.text('Quitar el aviso'));
    await t.pumpAndSettle();
    expect(_avisoGuardado(f)!['valor'], isNull);
    expect(find.textContaining('Falta: Activar la ONU'), findsOneWidget);
    expect(find.text('No pude activarla'), findsOneWidget);
  });

  testWidgets('SI ADEMÁS FALTA UN DATO, primero se nombra el dato; la ONU sigue en la lista de arriba',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion(campos: <Map<String, dynamic>>[
      _campo('a', 'paso_1'), _campo('serial', 'paso_2'), _campo('c', 'paso_3', obligatorio: true),
    ]);
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    expect(find.textContaining('Falta: Dato c · Activar la ONU'), findsOneWidget);
    await _irAlUltimoPaso(t);
    await _enviar(t);
    expect(find.text('Falta activar la ONU'), findsNothing,
        reason: 'el diálogo de la ONU es para cuando es lo único que falta');
    expect(find.textContaining('Datos del trabajo'), findsWidgets);
    expect(f.transiciones, isEmpty);
  });

  group('LOS CONTROLES: donde no se pide, nada cambia', () {
    Future<void> enviaSinPreguntar(WidgetTester t, FuenteDeEjecucionFalsa f,
        {String boton = 'Enviar a validación', String confirmar = 'Está bien, enviar'}) async {
      _pantallaAlta(t);
      await t.pumpWidget(_app(f));
      await t.pumpAndSettle();
      expect(find.textContaining('Falta:'), findsNothing);
      await _irAlUltimoPaso(t);
      await _enviar(t, boton: boton);
      expect(find.text('Falta activar la ONU'), findsNothing);
      expect(find.textContaining('Activar la ONU:'), findsNothing,
          reason: 'sin pedirla no hay línea de la ONU en el resumen');
      await t.tap(find.text(confirmar));
      await t.pumpAndSettle();
      expect(f.transiciones, hasLength(1));
    }

    testWidgets('el servidor dice que esta orden NO la pide', (WidgetTester t) async {
      await enviaSinPreguntar(t, _instalacion(pide: 0));
    });

    testWidgets('una orden bajada ANTES de la v34 (sin el dato) no se frena', (WidgetTester t) async {
      await enviaSinPreguntar(t, _instalacion(pide: null, activada: null));
    });

    testWidgets('la plantilla NO pone el botón de la ONU en ningún paso', (WidgetTester t) async {
      await enviaSinPreguntar(t, _instalacion(botonesDelPaso2: const <String>['ip']));
    });

    testWidgets('y el recuadro NO ofrece «No pude activarla» ni avisa solo: ese servidor no conoce el aviso',
        (WidgetTester t) async {
      _pantallaAlta(t);
      final FuenteDeEjecucionFalsa f = _instalacion(
          pide: null, activada: null, valores: <String, dynamic>{'serial': 'FHTT12345678'});
      await t.pumpWidget(_app(f, onu: _Onu(yaEstabaEnLaRed: true)));
      await t.pumpAndSettle();
      await t.tap(find.bySemanticsLabel(RegExp(r'^Paso 2(, completo)?$')));
      await t.pumpAndSettle();
      expect(find.text('Buscar la ONU en la red'), findsOneWidget, reason: 'activar se puede como siempre');
      expect(find.text('No pude activarla'), findsNothing);
      await t.tap(find.text('Buscar la ONU en la red'));
      await t.pumpAndSettle();
      expect(find.text('Esta ONU ya está activada en la red.'), findsOneWidget);
      expect(_avisoGuardado(f), isNull,
          reason: 'un servidor de antes rechazaría esa clave, y con ella todas las respuestas de la orden');
    });
  });

  testWidgets('TAMBIÉN FRENA «Finalizar» en una empresa que no valida a mano', (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion(valida: 0);
    await t.pumpWidget(_app(f));
    await t.pumpAndSettle();
    await _irAlUltimoPaso(t);
    await _enviar(t, boton: 'Finalizar');
    expect(find.text('Falta activar la ONU'), findsOneWidget);
    expect(find.textContaining('Antes de finalizar, activa la ONU'), findsOneWidget);
    expect(f.transiciones, isEmpty);
  });

  testWidgets('DESPUÉS DE APROBADA («Material y cierre») ya no se pregunta por la ONU',
      (WidgetTester t) async {
    _pantallaAlta(t);
    final FuenteDeEjecucionFalsa f = _instalacion();
    await t.pumpWidget(_app(f, soloMaterialYCierre: true));
    await t.pumpAndSettle();
    await t.tap(find.text('Guardar material y cierre'));
    await t.pumpAndSettle();
    expect(find.text('Falta activar la ONU'), findsNothing);
    expect(find.text('Antes de finalizar, revisá'), findsOneWidget);
    expect(find.textContaining('Activar la ONU'), findsNothing,
        reason: 'la oficina ya la revisó al aprobar');
  });
}

/// LA ONU SE ACTIVA ANTES DE ENVIAR A VALIDACIÓN (06/12/2026).
///
/// El usuario: «cómo se hace si el técnico se le olvidó activar la ONU». La
/// app no deja enviar sin activarla, con una salida —«No pude activarla», con
/// su motivo— que le avisa a la oficina.
///
///   1. LA REGLA, sola: cuándo se exige, cuándo ya está, cuándo alcanza el
///      aviso.
///   2. EL AVISO: cómo se lee, cómo viaja y cómo se dice.
///   3. EL CHECKLIST: la línea de la ONU frena, o no, igual que la regla.
///
/// Sin Flutter: es la cuenta que decide si un técnico puede enviar.
library;

import 'package:campo/features/ejecucion/cierre_de_orden.dart';
import 'package:campo/features/ejecucion/onu_antes_de_enviar.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> _orden({Object? pide = 1, Object? activada = 0}) => <String, dynamic>{
      'id': 'ot-1',
      'pide_activar_onu': pide,
      'onu_activada': activada,
    };

const Map<String, dynamic> _sinSenal = <String, dynamic>{
  claveOnuNoActivada: <String, dynamic>{'motivo': 'sin_senal', 'detalle': ''},
};

EstadoDeLaOnu _estado({
  Map<String, dynamic>? orden,
  Map<String, dynamic> valores = const <String, dynamic>{},
  bool sale = true,
  bool ahora = false,
}) =>
    estadoDeLaOnu(orden: orden ?? _orden(), valores: valores, elBotonSale: sale, activadaAhora: ahora);

CierreDeOrden _cierre(EstadoDeLaOnu onu, {AvisoDeOnu? aviso, String paso = 'Instalación',
        List<String> camposSinLlenar = const <String>[]}) =>
    CierreDeOrden.evaluar(
      camposObligatoriosSinLlenar: camposSinLlenar,
      requisitosDeFoto: const <dynamic>[],
      fotosCapturadas: const <Map<String, dynamic>>[],
      materialesRegistrados: const <Map<String, dynamic>>[],
      exigeFirma: false,
      hayFirma: false,
      onu: onu,
      avisoDeOnu: aviso,
      pasoDeLaOnu: paso,
    );

void main() {
  group('1. La regla', () {
    test('LA PIDE Y NO ESTÁ ACTIVADA NI AVISADA: falta', () {
      expect(_estado(), EstadoDeLaOnu.falta);
      expect(_estado(orden: _orden(pide: true, activada: false)), EstadoDeLaOnu.falta,
          reason: 'la base guarda 1/0, pero un bool también se entiende');
    });

    test('ACTIVADA: lo dice el servidor, o lo vio esta pantalla', () {
      expect(_estado(orden: _orden(activada: 1)), EstadoDeLaOnu.activada);
      expect(_estado(ahora: true), EstadoDeLaOnu.activada,
          reason: 'la fila se refresca recién en la próxima sincronización');
      expect(_estado(orden: _orden(activada: 1), valores: _sinSenal), EstadoDeLaOnu.activada,
          reason: 'avisó y después la activó: manda lo que pasó en la red');
    });

    test('NO ACTIVADA PERO AVISADA: no frena', () {
      expect(_estado(valores: _sinSenal), EstadoDeLaOnu.avisada);
    });

    test('UN AVISO QUITADO (nulo) o sin motivo no es un aviso', () {
      expect(_estado(valores: const <String, dynamic>{claveOnuNoActivada: null}), EstadoDeLaOnu.falta);
      expect(
          _estado(valores: const <String, dynamic>{
            claveOnuNoActivada: <String, dynamic>{'motivo': '', 'detalle': 'x'},
          }),
          EstadoDeLaOnu.falta);
      expect(_estado(valores: const <String, dynamic>{claveOnuNoActivada: 'sin_senal'}),
          EstadoDeLaOnu.falta,
          reason: 'lo que no tiene forma de aviso no destraba el envío');
    });

    test('EL SERVIDOR NO LA PIDE, o la orden se bajó antes de la v34: no se exige', () {
      expect(_estado(orden: _orden(pide: 0)), EstadoDeLaOnu.noSePide);
      expect(_estado(orden: _orden(pide: null)), EstadoDeLaOnu.noSePide,
          reason: 'frenar por un dato que el teléfono todavía no tiene sería peor');
      expect(estadoDeLaOnu(orden: null, valores: const <String, dynamic>{}, elBotonSale: true),
          EstadoDeLaOnu.noSePide);
    });

    test('EL BOTÓN NO LE SALE AL TÉCNICO: no se le puede exigir', () {
      expect(_estado(sale: false), EstadoDeLaOnu.noSePide,
          reason: 'un botón con «mostrar solo si…» que no se cumple no está en pantalla');
    });

    test('qué cuenta como activada, de lo que contesta el servidor', () {
      expect(esOnuActivada('activada'), isTrue);
      expect(esOnuActivada('ya_estaba'), isTrue);
      for (final Object? e in <Object?>['pedida', 'en_curso', 'fallida', 'no_espera', 'por_revisar', '', null]) {
        expect(esOnuActivada(e), isFalse, reason: '$e');
      }
    });
  });

  group('2. El aviso', () {
    test('se lee de lo guardado, y un motivo desconocido es «otro»', () {
      final AvisoDeOnu a = AvisoDeOnu.leer(<String, dynamic>{'motivo': 'no_aparece', 'detalle': ' probé 3 veces '})!;
      expect(a.motivo, 'no_aparece');
      expect(a.detalle, 'probé 3 veces');
      expect(AvisoDeOnu.leer(<String, dynamic>{'motivo': 'de_otra_version'})!.motivo, motivoOtro);
      expect(AvisoDeOnu.leer(null), isNull);
      expect(AvisoDeOnu.leer(<String, dynamic>{}), isNull);
    });

    test('viaja acotado: sin saltos de línea y con tope', () {
      final Map<String, dynamic> dato =
          AvisoDeOnu(motivo: 'otro', detalle: '  la caja\n no tenía \t luz  ${'x' * 400}').comoDato();
      expect(dato['motivo'], 'otro');
      expect((dato['detalle'] as String).startsWith('la caja no tenía luz x'), isTrue);
      expect((dato['detalle'] as String).length, maxDetalleDeOnu);
      expect(dato.keys.toSet(), <String>{'motivo', 'detalle'},
          reason: 'lo que el servidor guarda tiene que ser lo mismo que se manda');
    });

    test('«otro» exige decir qué pasó; los demás no', () {
      expect(const AvisoDeOnu(motivo: 'sin_senal').loQueLeFalta, isNull);
      expect(const AvisoDeOnu(motivo: 'otro').loQueLeFalta, isNotNull);
      expect(const AvisoDeOnu(motivo: 'otro', detalle: '  ab  ').loQueLeFalta, isNotNull);
      expect(const AvisoDeOnu(motivo: 'otro', detalle: 'sin luz en la caja').loQueLeFalta, isNull);
      expect(const AvisoDeOnu(motivo: 'inventado').loQueLeFalta, isNotNull);
    });

    test('se dice con palabras', () {
      expect(const AvisoDeOnu(motivo: 'sin_senal').texto, 'No hay señal en el sitio');
      expect(const AvisoDeOnu(motivo: 'no_aparece', detalle: 'probé 3 veces').texto,
          'La ONU no aparece en la red (probé 3 veces)');
      expect(const AvisoDeOnu(motivo: 'otro', detalle: 'El cliente no dejó entrar').texto,
          'El cliente no dejó entrar');
    });

    test('LA QUE YA ESTABA ACTIVADA lleva el serial, y no es un «no pude»', () {
      final AvisoDeOnu a = AvisoDeOnu.yaEstaba(' FHTT12345678 ');
      expect(a.esQueYaEstaba, isTrue);
      expect(a.comoDato(), <String, dynamic>{'motivo': 'ya_estaba', 'detalle': 'serial FHTT12345678'});
      expect(a.loQueLeFalta, isNull);
      expect(AvisoDeOnu.yaEstaba('').detalle, '');
      expect(const AvisoDeOnu(motivo: 'sin_senal').esQueYaEstaba, isFalse);
    });

    test('los motivos que se ofrecen son los que conoce el servidor', () {
      expect(motivosDeOnuNoActivada.keys.toList(),
          <String>['sin_senal', 'no_aparece', 'dio_error', 'ya_estaba', 'otro']);
    });
  });

  group('3. El checklist', () {
    test('SI NO SE PIDE no hay línea: no se inventa un requisito', () {
      final CierreDeOrden c = _cierre(EstadoDeLaOnu.noSePide);
      expect(c.requisitos.where((RequisitoDeCierre r) => r.clave == claveDeLaOnu), isEmpty);
      expect(c.puedeCerrar, isTrue);
    });

    test('FALTA: frena, y dice en qué paso se activa', () {
      final CierreDeOrden c = _cierre(EstadoDeLaOnu.falta);
      expect(c.puedeCerrar, isFalse);
      final RequisitoDeCierre r = c.bloqueantes.single;
      expect(r.clave, claveDeLaOnu);
      expect(r.titulo, 'Activar la ONU');
      expect(r.detalle, 'Actívala en el paso «Instalación», o avisa que no pudiste');
      expect(textoDeLoQueFalta(c.bloqueantes), 'Activar la ONU');
    });

    test('ES LA ÚLTIMA: es lo primero que falta solo cuando no falta nada más', () {
      final CierreDeOrden c = _cierre(EstadoDeLaOnu.falta, camposSinLlenar: <String>['Serial']);
      expect(c.bloqueantes, hasLength(2));
      expect(c.bloqueantes.first.clave, isEmpty, reason: 'primero se nombra el dato que falta');
      expect(c.requisitos.last.clave, claveDeLaOnu);
    });

    test('AVISADA: no frena y dice lo avisado', () {
      final CierreDeOrden c =
          _cierre(EstadoDeLaOnu.avisada, aviso: const AvisoDeOnu(motivo: 'sin_senal'));
      expect(c.puedeCerrar, isTrue);
      final RequisitoDeCierre r = c.requisitos.last;
      expect(r.estado, EstadoDeRequisito.opcional);
      expect(r.detalle, 'Sin activar. Avisaste a la oficina: No hay señal en el sitio');
      final RequisitoDeCierre ya =
          _cierre(EstadoDeLaOnu.avisada, aviso: AvisoDeOnu.yaEstaba('FHTT1')).requisitos.last;
      expect(ya.detalle, 'Ya estaba activada en la red. La oficina la revisa.');
    });

    test('ACTIVADA: completa', () {
      final CierreDeOrden c = _cierre(EstadoDeLaOnu.activada);
      expect(c.puedeCerrar, isTrue);
      expect(c.requisitos.last.estado, EstadoDeRequisito.completo);
      expect(c.requisitos.last.detalle, 'Activada en la red');
    });
  });
}

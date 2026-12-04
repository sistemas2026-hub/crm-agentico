/// LA FOTO COTEJA LO ESCRITO (04/12/2026). Qué fotos se leen y cómo: solo las
/// marcadas, la última de cada una, sin volver a leer el mismo archivo, y lo
/// que no se puede leer queda AUSENTE. El lector de verdad (ML Kit) se
/// reemplaza por uno falso. Ver SPEC/objetivos/cotejo-foto-datos.md.
library;

import 'dart:io';

import 'package:campo/core/cotejo/texto_de_las_fotos.dart';
import 'package:flutter_test/flutter_test.dart';

class _LectorFalso implements LectorDeTexto {
  _LectorFalso(this.textos);

  final Map<String, String?> textos;
  final List<String> leidas = <String>[];

  @override
  Future<String?> leer(String rutaDeArchivo) async {
    leidas.add(rutaDeArchivo);
    final String nombre = rutaDeArchivo.split(Platform.pathSeparator).last;
    if (nombre == 'rompe.jpg') throw StateError('el lector se cayó');
    return textos[nombre];
  }
}

const List<Map<String, dynamic>> _requisitos = <Map<String, dynamic>>[
  <String, dynamic>{'id': 'cedula_delante', 'cotejar': 'documento'},
  <String, dynamic>{'id': 'cedula_detras', 'cotejar': 'documento'},
  <String, dynamic>{'id': 'recibo', 'cotejar': 'direccion'},
  <String, dynamic>{'id': 'foto_precinto', 'cotejar': 'precinto'},
  <String, dynamic>{'id': 'onu'},
];

void main() {
  late Directory dir;
  late String Function(String) ruta;

  setUp(() {
    TextoDeLasFotos.olvidarTodo();
    dir = Directory.systemTemp.createTempSync('cotejo');
    ruta = (String nombre) {
      final File f = File('${dir.path}${Platform.pathSeparator}$nombre')..writeAsStringSync('x');
      return f.path;
    };
  });
  tearDown(() => dir.deleteSync(recursive: true));

  Map<String, dynamic> ev(String requisito, String archivo, int creada) => <String, dynamic>{
        'requisito_id': requisito, 'archivo_path': archivo, 'created_at': creada};

  test('cada marca con su texto; el documento junta las dos caras', () async {
    final _LectorFalso lector = _LectorFalso(<String, String?>{
      'delante.jpg': 'NUMERO 1.098.765.432', 'detras.jpg': 'PEREZ JUAN',
      'recibo.jpg': 'CARRERA 10 NO 5 20', 'precinto.jpg': '0514', 'onu.jpg': 'NO SE LEE'});
    final TextoDeLasFotos t = TextoDeLasFotos(
        lector: lector,
        evidenciasDeLaOrden: () async => <Map<String, dynamic>>[
              ev('cedula_delante', ruta('delante.jpg'), 1),
              ev('cedula_detras', ruta('detras.jpg'), 2),
              ev('recibo', ruta('recibo.jpg'), 3),
              ev('foto_precinto', ruta('precinto.jpg'), 4),
              ev('onu', ruta('onu.jpg'), 5),
            ]);
    final Map<String, String> r = await t.leer(_requisitos);
    expect(r['documento'], contains('1.098.765.432'));
    expect(r['documento'], contains('PEREZ JUAN'));
    expect(r['direccion'], 'CARRERA 10 NO 5 20');
    expect(r['precinto'], '0514');
    expect(lector.leidas.any((String p) => p.endsWith('onu.jpg')), isFalse,
        reason: 'una foto sin marca no se lee');
  });

  test('de cada requisito, la ÚLTIMA foto', () async {
    final _LectorFalso lector =
        _LectorFalso(<String, String?>{'vieja.jpg': '0001', 'nueva.jpg': '0514'});
    final TextoDeLasFotos t = TextoDeLasFotos(
        lector: lector,
        evidenciasDeLaOrden: () async => <Map<String, dynamic>>[
              ev('foto_precinto', ruta('nueva.jpg'), 9),
              ev('foto_precinto', ruta('vieja.jpg'), 1),
            ]);
    expect((await t.leer(_requisitos))['precinto'], '0514');
  });

  test('un archivo que no está en este teléfono deja la marca AUSENTE', () async {
    final TextoDeLasFotos t = TextoDeLasFotos(
        lector: _LectorFalso(<String, String?>{'recibo.jpg': 'X'}),
        evidenciasDeLaOrden: () async => <Map<String, dynamic>>[
              ev('recibo', '${dir.path}${Platform.pathSeparator}no_existe.jpg', 1)]);
    expect((await t.leer(_requisitos)).containsKey('direccion'), isFalse);
  });

  test('el mismo archivo se lee UNA vez', () async {
    final _LectorFalso lector = _LectorFalso(<String, String?>{'recibo.jpg': 'CALLE 1'});
    final String r = ruta('recibo.jpg');
    Future<List<Map<String, dynamic>>> evidencias() async =>
        <Map<String, dynamic>>[ev('recibo', r, 1)];
    await TextoDeLasFotos(lector: lector, evidenciasDeLaOrden: evidencias).leer(_requisitos);
    await TextoDeLasFotos(lector: lector, evidenciasDeLaOrden: evidencias).leer(_requisitos);
    expect(lector.leidas.length, 1);
  });

  test('si el lector falla, la marca queda ausente y no se propaga', () async {
    final TextoDeLasFotos t = TextoDeLasFotos(
        lector: _LectorFalso(<String, String?>{'recibo.jpg': 'CALLE 1'}),
        evidenciasDeLaOrden: () async => <Map<String, dynamic>>[
              ev('foto_precinto', ruta('rompe.jpg'), 1),
              ev('recibo', ruta('recibo.jpg'), 2),
            ]);
    final Map<String, String> r = await t.leer(_requisitos);
    expect(r.containsKey('precinto'), isFalse);
    expect(r['direccion'], 'CALLE 1', reason: 'las demás se siguen leyendo');
  });
}

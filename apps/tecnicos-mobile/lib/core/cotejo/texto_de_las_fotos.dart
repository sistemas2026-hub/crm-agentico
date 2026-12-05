/// EL TEXTO DE LAS FOTOS QUE SE COTEJAN  --  04/12/2026
///
/// Lee, en el teléfono, el texto de las fotos que la plantilla marca con
/// `cotejar` (la cédula, el recibo, el precinto), para que
/// `cotejo_de_foto.dart` lo compare con lo escrito. Ver
/// SPEC/objetivos/cotejo-foto-datos.md.
///
/// EL TEXTO LEÍDO NO SALE DEL TELÉFONO. Es el texto de una cédula: no va a
/// ningún log, ni a la sincronización, ni a la base local. Vive en memoria
/// mientras la app está abierta; si se cierra, se vuelve a leer la foto, que
/// sigue en el teléfono. Un error se trata sin registrar NADA: ni el texto ni
/// el mensaje de la excepción, que podría traerlo.
library;

import 'dart:io';
import 'dart:math' as math;

import 'package:google_mlkit_text_recognition/google_mlkit_text_recognition.dart';

import 'renglones.dart';

/// Lo que lee el texto de una imagen. `null` = no se pudo.
abstract class LectorDeTexto {
  Future<String?> leer(String rutaDeArchivo);
}

/// El de verdad: Google ML Kit, alfabeto latino, con el modelo DENTRO de la
/// app (`com.google.mlkit:text-recognition`, no el de Play Services): lee sin
/// señal y la imagen no sale del equipo.
class LectorDeTextoEnElEquipo implements LectorDeTexto {
  @override
  Future<String?> leer(String rutaDeArchivo) async {
    final TextRecognizer r = TextRecognizer(script: TextRecognitionScript.latin);
    try {
      final RecognizedText t = await r.processImage(InputImage.fromFilePath(rutaDeArchivo));
      //  POR RENGLONES (04/12/2026): el lector da bloques, no renglones, y en
      //  un recibo a dos columnas «Dirección:» quedaba lejos de su valor. Si
      //  las esquinas no sirven, el texto como lo dio el lector.
      return enRenglones(<LineaLeida>[
            for (final TextBlock b in t.blocks)
              for (final TextLine l in b.lines)
                LineaLeida(l.text, <math.Point<double>>[
                  for (final math.Point<int> p in l.cornerPoints)
                    math.Point<double>(p.x.toDouble(), p.y.toDouble()),
                ]),
          ]) ??
          t.text;
    } catch (_) {
      return null;
    } finally {
      await r.close();
    }
  }
}

class TextoDeLasFotos {
  TextoDeLasFotos({
    LectorDeTexto? lector,
    required Future<List<Map<String, dynamic>>> Function() evidenciasDeLaOrden,
  })  : _lector = lector ?? LectorDeTextoEnElEquipo(),
        _evidencias = evidenciasDeLaOrden;

  final LectorDeTexto _lector;
  final Future<List<Map<String, dynamic>>> Function() _evidencias;

  /// Por ruta: una foto no cambia (el archivo se llama como su evidencia), así
  /// que leerla dos veces es gastar batería. Compartida entre pantallas.
  static final Map<String, String> _leidas = <String, String>{};

  /// Para las pruebas.
  static void olvidarTodo() => _leidas.clear();

  /// marca -> texto leído. `documento` junta el de todas sus fotos (las dos
  /// caras de la cédula). Una marca sin foto en este teléfono, o cuya foto no
  /// se pudo leer, NO aparece: no es lo mismo que una foto sin texto.
  Future<Map<String, String>> leer(List<dynamic> requisitosDeEvidencia) async {
    final Map<String, String> marcaDe = <String, String>{
      for (final dynamic r in requisitosDeEvidencia)
        if (r is Map && (r['cotejar'] ?? '').toString().isNotEmpty && r['id'] != null)
          r['id'].toString(): r['cotejar'].toString(),
    };
    if (marcaDe.isEmpty) return <String, String>{};

    //  De cada requisito marcado, la ÚLTIMA foto: la que vale es la que quedó.
    final Map<String, Map<String, dynamic>> ultima = <String, Map<String, dynamic>>{};
    for (final Map<String, dynamic> e in await _evidencias()) {
      final String req = (e['requisito_id'] ?? '').toString();
      if (!marcaDe.containsKey(req)) continue;
      final Map<String, dynamic>? antes = ultima[req];
      if (antes == null || _creada(e) > _creada(antes)) ultima[req] = e;
    }

    final Map<String, List<String>> porMarca = <String, List<String>>{};
    for (final MapEntry<String, Map<String, dynamic>> par in ultima.entries) {
      final String? texto = await _textoDe((par.value['archivo_path'] ?? '').toString());
      if (texto != null) (porMarca[marcaDe[par.key]!] ??= <String>[]).add(texto);
    }
    return <String, String>{
      for (final MapEntry<String, List<String>> m in porMarca.entries) m.key: m.value.join('\n'),
    };
  }

  static int _creada(Map<String, dynamic> e) => (e['created_at'] as num?)?.toInt() ?? 0;

  Future<String?> _textoDe(String ruta) async {
    if (ruta.isEmpty) return null;
    final String? ya = _leidas[ruta];
    if (ya != null) return ya;
    if (!File(ruta).existsSync()) return null;
    try {
      final String? texto = await _lector.leer(ruta);
      if (texto != null) _leidas[ruta] = texto;
      return texto;
    } catch (_) {
      return null;
    }
  }
}

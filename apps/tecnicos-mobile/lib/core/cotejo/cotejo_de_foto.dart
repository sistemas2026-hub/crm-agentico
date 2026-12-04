/// LA FOTO COTEJA LO ESCRITO  --  04/12/2026
///
/// El usuario: «que al momento de montar la foto corrija o rectifique que estén
/// bien escritos los datos», de la cédula, el recibo público y el precinto.
/// Ver SPEC/objetivos/cotejo-foto-datos.md.
///
/// Acá solo se COMPARA: lo escrito contra el texto que el teléfono leyó de la
/// foto (`texto_de_las_fotos.dart`). Funciones puras, sin modelo: el código
/// calcula (CLAUDE.md §4).
///
/// LA REGLA QUE MANDA: ANTE LA DUDA, CALLAR. Un aviso que salta en casi todas
/// las fotos se aprende a ignorar y deja de servir. Por eso «no se pudo leer»
/// es la salida para todo lo dudoso, y una propuesta solo existe cuando hay UNA
/// candidata clara. Las constantes de abajo arrancan conservadoras y se afinan
/// con uso real.
library;

enum EstadoDeCotejo { coincide, noCoincide, noSePudoLeer }

class ResultadoDeCotejo {
  const ResultadoDeCotejo(this.estado, {this.propuesta, this.faltan = const <String>[]});

  final EstadoDeCotejo estado;

  /// Lo que dice la foto, para «Usar el de la foto». Solo en números, y solo
  /// si hay una candidata clara: nunca se adivina entre dos.
  final String? propuesta;

  /// Las palabras del nombre que no aparecen en la foto, como las escribió el
  /// técnico (en mayúsculas).
  final List<String> faltan;

  static const ResultadoDeCotejo noSePudo = ResultadoDeCotejo(EstadoDeCotejo.noSePudoLeer);
}

/// Una cédula colombiana tiene de 6 a 10 dígitos: con menos, es otro número de
/// la foto (una fecha, la estatura).
const int digitosMinimosDocumento = 6;

/// Hasta dos dígitos cambiados o corridos todavía es «el mismo número mal
/// escrito»; con más, probablemente es otro número de la foto.
const int diferenciasDocumento = 2;

/// Un precinto tiene pocos dígitos («0514»): con menos de tres es ruido.
const int digitosMinimosPrecinto = 3;

/// En un número de cuatro dígitos, dos cambiados ya es la mitad: uno solo.
const int diferenciasPrecinto = 1;

/// La mitad de las palabras de la dirección escrita tiene que estar en el
/// recibo. Bajo a propósito: un recibo trae varias direcciones (la de la
/// empresa, la del pago) y el reconocimiento pierde palabras.
const double umbralDireccion = 0.5;

/// Con menos palabras que esto, la foto no se leyó: no hay con qué comparar.
const int palabrasMinimasDelRecibo = 5;

// ---------------------------------------------------------------------------
//  NÚMEROS
// ---------------------------------------------------------------------------

/// El documento o el precinto escrito contra la foto. Los dígitos de la foto
/// separados por un punto, una coma o un espacio se juntan («1.098.765.432»),
/// probando todas las uniones de grupos vecinos: así «1.098.765.432 12 05
/// 1990» no se pega en un solo número. El cero de adelante cuenta.
ResultadoDeCotejo cotejarNumero(String escrito, String textoLeido,
    {required int minimoDeDigitos, required int maximoDeDiferencias}) {
  final String n = escrito.trim();
  if (n.isEmpty || !RegExp(r'^\d+$').hasMatch(n)) return ResultadoDeCotejo.noSePudo;
  final Set<String> candidatos = _numerosDe(textoLeido, minimoDeDigitos);
  if (candidatos.contains(n)) return const ResultadoDeCotejo(EstadoDeCotejo.coincide);

  int mejor = maximoDeDiferencias + 1;
  final List<String> cerca = <String>[];
  for (final String c in candidatos) {
    if ((c.length - n.length).abs() > 1) continue;
    final int d = _distancia(n, c);
    if (d < mejor) {
      mejor = d;
      cerca
        ..clear()
        ..add(c);
    } else if (d == mejor) {
      cerca.add(c);
    }
  }
  if (mejor > maximoDeDiferencias) return ResultadoDeCotejo.noSePudo;
  return ResultadoDeCotejo(EstadoDeCotejo.noCoincide,
      propuesta: cerca.length == 1 ? cerca.single : null);
}

/// Cada unión de grupos de dígitos vecinos, de `minimo` dígitos o más.
Set<String> _numerosDe(String texto, int minimo) {
  final Set<String> salida = <String>{};
  //  Una corrida: grupos de dígitos separados por UN punto, coma o espacio.
  for (final RegExpMatch m in RegExp(r'\d+(?:[., ]\d+)*').allMatches(texto)) {
    final List<String> grupos = RegExp(r'\d+').allMatches(m.group(0)!).map((x) => x.group(0)!).toList();
    for (int i = 0; i < grupos.length; i++) {
      final StringBuffer b = StringBuffer();
      for (int j = i; j < grupos.length; j++) {
        b.write(grupos[j]);
        if (b.length >= minimo) salida.add(b.toString());
      }
    }
  }
  return salida;
}

int _distancia(String a, String b) {
  List<int> previa = List<int>.generate(b.length + 1, (int j) => j);
  for (int i = 1; i <= a.length; i++) {
    final List<int> fila = <int>[i, ...List<int>.filled(b.length, 0)];
    for (int j = 1; j <= b.length; j++) {
      final int costo = a[i - 1] == b[j - 1] ? 0 : 1;
      fila[j] = <int>[previa[j] + 1, fila[j - 1] + 1, previa[j - 1] + costo]
          .reduce((int x, int y) => x < y ? x : y);
    }
    previa = fila;
  }
  return previa[b.length];
}

// ---------------------------------------------------------------------------
//  NOMBRE
// ---------------------------------------------------------------------------

/// Cada palabra del nombre y del apellido tiene que aparecer en la foto. No se
/// propone corrección: leer un nombre por foto es menos confiable que leer
/// números. Si no aparece NINGUNA, la foto no se leyó (o no es la cédula).
ResultadoDeCotejo cotejarNombre(String nombre, String apellido, String textoLeido) {
  final List<String> escritas = '$nombre $apellido'
      .toUpperCase()
      .split(RegExp(r'\s+'))
      .where((String p) => _llano(p).length >= 2)
      .toList();
  if (escritas.isEmpty) return ResultadoDeCotejo.noSePudo;
  final Set<String> leidas = _palabras(textoLeido).toSet();
  final List<String> faltan = <String>[
    for (final String p in escritas)
      if (!leidas.contains(_llano(p))) p,
  ];
  if (faltan.isEmpty) return const ResultadoDeCotejo(EstadoDeCotejo.coincide);
  if (faltan.length == escritas.length) return ResultadoDeCotejo.noSePudo;
  return ResultadoDeCotejo(EstadoDeCotejo.noCoincide, faltan: faltan);
}

// ---------------------------------------------------------------------------
//  DIRECCIÓN
// ---------------------------------------------------------------------------

/// Las abreviaturas que se escriben de varias formas, a una sola. COPIA de
/// `nucleo/seguimiento/direcciones.py::ABREVIATURAS`: si cambia allá, acá.
const Map<String, String> _abreviaturas = <String, String>{
  'cra': 'cr', 'kra': 'cr', 'carrera': 'cr', 'kr': 'cr', 'cr': 'cr',
  'calle': 'cl', 'cll': 'cl', 'cl': 'cl',
  'diagonal': 'dg', 'dg': 'dg',
  'transversal': 'tv', 'tv': 'tv', 'tr': 'tv',
  'avenida': 'av', 'av': 'av',
  'manzana': 'mz', 'mz': 'mz',
  'casa': 'cs', 'cs': 'cs',
  'barrio': 'br', 'br': 'br',
};

/// Lo que no dice nada de DÓNDE: «No», «#», «N°». Misma copia.
const Set<String> _relleno = <String>{'no', 'numero', 'n'};

/// Qué parte de la dirección escrita aparece en el recibo. No se propone
/// corrección: un recibo trae varias direcciones.
ResultadoDeCotejo cotejarDireccion(String escrita, String textoLeido) {
  final List<String> palabrasDelRecibo = _palabras(textoLeido);
  final Set<String> w = _direccion(escrita);
  if (w.isEmpty || palabrasDelRecibo.length < palabrasMinimasDelRecibo) {
    return ResultadoDeCotejo.noSePudo;
  }
  final Set<String> o = _direccion(textoLeido);
  final double parte = w.intersection(o).length / w.length;
  return ResultadoDeCotejo(
      parte >= umbralDireccion ? EstadoDeCotejo.coincide : EstadoDeCotejo.noCoincide);
}

Set<String> _direccion(String texto) => <String>{
      for (final String p in _palabras(texto).map((String x) => x.toLowerCase()))
        if (!_relleno.contains(p)) _abreviaturas[p] ?? p,
    };

// ---------------------------------------------------------------------------
//  TEXTO LLANO
// ---------------------------------------------------------------------------

const Map<String, String> _sinTilde = <String, String>{
  'Á': 'A', 'É': 'E', 'Í': 'I', 'Ó': 'O', 'Ú': 'U', 'Ü': 'U', 'Ñ': 'N',
  'á': 'A', 'é': 'E', 'í': 'I', 'ó': 'O', 'ú': 'U', 'ü': 'U', 'ñ': 'N',
};

/// Mayúsculas, sin tildes, la eñe como ene, y sin signos.
String _llano(String texto) {
  final StringBuffer b = StringBuffer();
  for (final String ch in texto.split('')) {
    b.write(_sinTilde[ch] ?? ch.toUpperCase());
  }
  return b.toString().replaceAll(RegExp(r'[^A-Z0-9]+'), ' ').trim();
}

List<String> _palabras(String texto) =>
    _llano(texto).split(' ').where((String p) => p.isNotEmpty).toList();

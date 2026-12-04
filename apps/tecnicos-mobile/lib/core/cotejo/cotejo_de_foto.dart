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

/// `incompleto`: lo escrito todavía está a medias (un prefijo de lo que dice la
/// foto, o más corto que el mínimo). No se dice NADA: avisar mientras alguien
/// escribe es avisar de más (revisión final, 04/12/2026).
enum EstadoDeCotejo { coincide, noCoincide, noSePudoLeer, incompleto }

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

/// Tres de cada cuatro palabras de la dirección escrita tienen que estar en
/// UNA línea del recibo (o en dos seguidas). Era la mitad contra el recibo
/// entero, y la revisión final midió que así cinco direcciones distintas
/// daban «coincide» con el mismo recibo: dos números sueltos de una fecha o
/// un valor alcanzaban (04/12/2026).
const double umbralDireccion = 0.75;

/// Con menos palabras que esto, la foto no se leyó: no hay con qué comparar.
const int palabrasMinimasDelRecibo = 5;

// ---------------------------------------------------------------------------
//  NÚMEROS
// ---------------------------------------------------------------------------

/// El documento o el precinto escrito contra la foto. El cero de adelante cuenta.
///
/// LO QUE CAMBIÓ LA REVISIÓN FINAL (04/12/2026), cada caso medido:
///  * Un número con puntos o comas de miles es UNO: de «1.098.765.432» antes
///    salían «1098765» y «765432», y la foto proponía un pedazo o daba
///    «coincide» con una cédula a medias.
///  * Una I, una l o una O pegadas a dígitos son 1 y 0: ML Kit las confunde, y
///    el dígito perdido cortaba el número.
///  * Una candidata que es lo escrito SIN un borde es la foto que perdió un
///    carácter, no un error del técnico: no se propone (proponía quitarle el
///    cero a «0514»).
///  * Lo escrito a medias (prefijo de lo que dice la foto, o más corto que el
///    mínimo) es `incompleto`: mientras alguien escribe no se avisa.
ResultadoDeCotejo cotejarNumero(String escrito, String textoLeido,
    {required int minimoDeDigitos, required int maximoDeDiferencias}) {
  final String n = escrito.trim();
  if (n.isEmpty || !RegExp(r'^\d+$').hasMatch(n)) return ResultadoDeCotejo.noSePudo;
  final Set<String> candidatos = _numerosDe(_digitosLeidos(textoLeido), minimoDeDigitos);
  if (candidatos.contains(n)) return const ResultadoDeCotejo(EstadoDeCotejo.coincide);
  //  A medias = le faltan DOS o más del final. Al que le falta UNO se le avisa:
  //  «terminé con un dígito de menos» es justo el error que esto busca, y
  //  callarlo como «todavía escribe» lo escondía (revisión final de la
  //  1.0.43). Mientras se escribe, el aviso aparece un solo dígito antes.
  if (n.length < minimoDeDigitos ||
      candidatos.any((String c) => c.length >= n.length + 2 && c.startsWith(n))) {
    return const ResultadoDeCotejo(EstadoDeCotejo.incompleto);
  }

  int mejor = maximoDeDiferencias + 1;
  final List<String> cerca = <String>[];
  for (final String c in candidatos) {
    if ((c.length - n.length).abs() > 1) continue;
    //  La foto perdió un carácter de un borde: no se propone quitarlo.
    if (c.length < n.length && (n.startsWith(c) || n.endsWith(c))) continue;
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

/// I, l y O pegadas a un dígito (o a un punto entre dígitos) son 1 y 0, pero
/// solo SUELTAS: la «o» de «No.0514» es parte de una palabra, y convertirla
/// proponía «00514» (revisión final de la 1.0.43, medido).
String _digitosLeidos(String texto) => texto.replaceAllMapped(
    RegExp(r'(?<![A-Za-z])[OoIl](?=[.,]?\d)|(?<=\d[.,]?)[OoIl](?![A-Za-z])'),
    (Match m) => 'Oo'.contains(m.group(0)!) ? '0' : '1');

/// Los números de la foto. Uno con puntos o comas es uno solo, entero. Los
/// separados por UN espacio en grupos de tres («1 098 765 432») se juntan, y
/// solo la secuencia entera: nunca un pedazo.
Set<String> _numerosDe(String texto, int minimo) {
  final Set<String> salida = <String>{};
  final List<RegExpMatch> trozos = RegExp(r'\d+(?:[.,]\d+)*').allMatches(texto).toList();
  bool sigue(int j) =>
      j > 0 &&
      texto.substring(trozos[j - 1].end, trozos[j].start) == ' ' &&
      RegExp(r'^\d{3}$').hasMatch(trozos[j].group(0)!) &&
      !RegExp(r'[.,]').hasMatch(trozos[j - 1].group(0)!);
  for (int i = 0; i < trozos.length; i++) {
    if (sigue(i)) continue; //  es parte de la secuencia que empezó antes
    int j = i;
    while (j + 1 < trozos.length && sigue(j + 1)) {
      j++;
    }
    final String entero = <String>[
      for (int k = i; k <= j; k++) trozos[k].group(0)!.replaceAll(RegExp(r'[.,]'), ''),
    ].join();
    if (entero.length >= minimo) salida.add(entero);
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
/// Una palabra compuesta («Pérez-Gómez») está si están sus partes; una que es
/// el comienzo de otra de la foto («PE» de «PEREZ») está a medias: mientras
/// se escribe no se avisa (revisión final, 04/12/2026).
ResultadoDeCotejo cotejarNombre(String nombre, String apellido, String textoLeido) {
  final List<String> escritas = '$nombre $apellido'
      .toUpperCase()
      .split(RegExp(r'\s+'))
      .where((String p) => _llano(p).length >= 2)
      .toList();
  if (escritas.isEmpty) return ResultadoDeCotejo.noSePudo;
  final Set<String> leidas = _palabras(textoLeido).toSet();
  bool aMedias = false;
  final List<String> faltan = <String>[];
  for (final String p in escritas) {
    final List<String> partes = _palabras(p);
    if (partes.every(leidas.contains)) continue;
    if (partes.every((String x) =>
        //  A medias si le faltan DOS o más letras: «JUAN» contra «JUANA» es
        //  otro nombre, y se avisa (revisión final de la 1.0.43).
        leidas.contains(x) || leidas.any((String l) => l.length >= x.length + 2 && l.startsWith(x)))) {
      aMedias = true;
      continue;
    }
    faltan.add(p);
  }
  if (faltan.isEmpty) {
    return ResultadoDeCotejo(aMedias ? EstadoDeCotejo.incompleto : EstadoDeCotejo.coincide);
  }
  if (faltan.length == escritas.length) return ResultadoDeCotejo.noSePudo;
  return ResultadoDeCotejo(EstadoDeCotejo.noCoincide, faltan: faltan);
}

// ---------------------------------------------------------------------------
//  DIRECCIÓN
// ---------------------------------------------------------------------------

/// Las abreviaturas que se escriben de varias formas, a una sola. Basada en
/// `nucleo/seguimiento/direcciones.py::ABREVIATURAS`, más «diag» y «transv»
/// (revisión final de la 1.0.43: «Diagonal» contra «DIAG» avisaba).
const Map<String, String> _abreviaturas = <String, String>{
  'cra': 'cr', 'kra': 'cr', 'carrera': 'cr', 'kr': 'cr', 'cr': 'cr',
  'calle': 'cl', 'cll': 'cl', 'cl': 'cl',
  'diagonal': 'dg', 'dg': 'dg', 'diag': 'dg',
  'transversal': 'tv', 'tv': 'tv', 'tr': 'tv', 'transv': 'tv',
  'avenida': 'av', 'av': 'av',
  'manzana': 'mz', 'mz': 'mz',
  'casa': 'cs', 'cs': 'cs',
  'barrio': 'br', 'br': 'br',
};

/// Lo que no dice nada de DÓNDE: «No», «#», «N°». Misma copia.
const Set<String> _relleno = <String>{'no', 'numero', 'n'};

/// Qué parte de la dirección escrita aparece en UNA línea del recibo (o en
/// dos seguidas, por si el reconocimiento la partió). No contra el recibo
/// entero: ahí hay fechas, valores y la dirección de la empresa, y dos números
/// sueltos alcanzaban para «coincide» (revisión final, 04/12/2026). No se
/// propone corrección: un recibo tiene varias direcciones.
ResultadoDeCotejo cotejarDireccion(String escrita, String textoLeido) {
  final Set<String> w = _direccion(escrita);
  if (w.isEmpty || _palabras(textoLeido).length < palabrasMinimasDelRecibo) {
    return ResultadoDeCotejo.noSePudo;
  }
  final List<String> lineas =
      textoLeido.split(RegExp(r'[\r\n]+')).where((String l) => l.trim().isNotEmpty).toList();
  //  EL COMIENZO VA SEGUIDO: la vía y su número («cl 10») juntos, en orden.
  //  Sin esto, «Calle 10 # 5-20» coincidía con «CALLE 80 # 12-40» más una
  //  línea de fechas que trae «10» y «20» (medido, 04/12/2026).
  final List<String> escrito = _secuenciaDeDireccion(escrita);
  bool empiezaIgual(List<String> s) {
    if (escrito.length < 2) return true;
    for (int k = 0; k + 1 < s.length; k++) {
      if (s[k] == escrito[0] && s[k + 1] == escrito[1]) return true;
    }
    return false;
  }

  double mejor = 0;
  for (int i = 0; i < lineas.length; i++) {
    for (final String ventana in <String>[
      lineas[i],
      if (i + 1 < lineas.length) '${lineas[i]} ${lineas[i + 1]}',
    ]) {
      final List<String> s = _secuenciaDeDireccion(ventana);
      if (!empiezaIgual(s)) continue;
      final double parte = w.intersection(s.toSet()).length / w.length;
      if (parte > mejor) mejor = parte;
    }
  }
  return ResultadoDeCotejo(
      mejor >= umbralDireccion ? EstadoDeCotejo.coincide : EstadoDeCotejo.noCoincide);
}

Set<String> _direccion(String texto) => _secuenciaDeDireccion(texto).toSet();

/// Las palabras de una dirección, EN ORDEN, sin relleno y con las
/// abreviaturas unificadas. Letra y número pegados se separan: «45B» es «45 B»
/// y «Cra10» es «Cra 10» (revisión final de la 1.0.43: avisaba en amarillo
/// sobre la misma dirección escrita de otra forma).
List<String> _secuenciaDeDireccion(String texto) => <String>[
      for (final String p in _palabras(texto
              .replaceAllMapped(RegExp(r'(\d)([A-Za-z])'), (Match m) => '${m[1]} ${m[2]}')
              .replaceAllMapped(RegExp(r'([A-Za-z])(\d)'), (Match m) => '${m[1]} ${m[2]}'))
          .map((String x) => x.toLowerCase()))
        if (!_relleno.contains(p)) _abreviaturas[p] ?? p,
    ];

// ---------------------------------------------------------------------------
//  TEXTO LLANO
// ---------------------------------------------------------------------------

const Map<String, String> _sinTilde = <String, String>{
  'Á': 'A', 'É': 'E', 'Í': 'I', 'Ó': 'O', 'Ú': 'U', 'Ü': 'U', 'Ñ': 'N',
  'á': 'A', 'é': 'E', 'í': 'I', 'ó': 'O', 'ú': 'U', 'ü': 'U', 'ñ': 'N',
};

/// Mayúsculas, sin tildes, la eñe como ene, y sin signos. También la tilde
/// escrita aparte (una N seguida de la tilde combinante, como la dejan
/// algunos teclados): se borra la marca y queda la letra.
String _llano(String texto) {
  final StringBuffer b = StringBuffer();
  for (final String ch in texto.replaceAll(RegExp('[\u0300-\u036f]'), '').split('')) {
    b.write(_sinTilde[ch] ?? ch.toUpperCase());
  }
  return b.toString().replaceAll(RegExp(r'[^A-Z0-9]+'), ' ').trim();
}

List<String> _palabras(String texto) =>
    _llano(texto).split(' ').where((String p) => p.isNotEmpty).toList();
